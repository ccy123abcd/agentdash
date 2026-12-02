"""Windows 托盘图标（纯 ctypes，不依赖 pystray / Pillow）。

为什么自己写：
  - pystray 会拖进 Pillow（~15MB）和它自己的一套线程模型，而托盘总共 200 行 Win32 就够；
  - 更重要的是**消息循环的归属**。托盘必须有一个真实的顶层窗口 + 自己的
    GetMessage 循环。如果把循环跑在会被业务阻塞的线程上（比如看板那种每 1.5 秒
    做一次全量系统采集的线程），表现就是"图标在，但点不动、菜单不弹"。

本模块踩过的坑，全部在这里显式处理：
  1. **必须是顶层窗口，不能用 message-only 窗口。**
     HWND_MESSAGE 窗口收不到 TaskbarCreated 广播，Explorer 重启后图标就永久消失。
  2. **WNDPROC 回调必须保持引用。** 局部变量一回收，窗口过程就变野指针，表现为随机崩溃。
  3. **弹菜单前要 SetForegroundWindow，之后要 PostMessage(WM_NULL)。**
     否则菜单点外面不会消失，会一直挂在屏幕上。
  4. **图标路径必须绝对化。** 从安装器或开机自启动拉起时 CWD 不是程序目录，
     相对路径 LoadImage 失败，图标静默不显示（无任何报错）。
  5. **退出必须 NIM_DELETE。** 进程被强杀会在任务栏留下"幽灵图标"，
     鼠标划过去才消失，用户会以为程序还在跑。
  6. **图标要用多尺寸 .ico。** 系统按 DPI 取 16/20/24px，单尺寸图会被拉伸糊掉。
  7. **提权运行时必须 ChangeWindowMessageFilterEx 放行 TaskbarCreated。**
     否则 UIPI 会拦掉广播，"以管理员身份跑过一次之后图标就再也不回来"。
  8. **收到 WM_DISPLAYCHANGE 要按新的 SM_CXSMICON 重载图标。**
     改分辨率/缩放后不重载，系统会拉伸旧位图，图标糊掉。
  9. **菜单关闭后要 NIM_SETFOCUS。** 官方文档：图标展示完快捷菜单、
     用户按 ESC 取消之后，用 NIM_SETFOCUS 把焦点交回通知区域。

依据（2026-11-05 核对）：
  - NOTIFYICONDATAW 字段与 cbSize：
    https://learn.microsoft.com/en-us/windows/win32/api/shellapi/ns-shellapi-notifyicondataw
    结论：Vista+ 直接用 `sizeof(NOTIFYICONDATAW)`（本机 x64 = 976 字节）。
  - Shell_NotifyIconW 与 NIM_SETFOCUS：
    https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-shell_notifyiconw
  - 通知区域概念文档（强烈推荐 NOTIFYICON_VERSION_4、高 DPI 要 16px+32px 图标）：
    https://learn.microsoft.com/en-us/windows/win32/shell/notification-area
  - 参考实现（pystray `_win32.py`）：
    https://github.com/moses-palmer/pystray/blob/master/lib/pystray/_win32.py
    它的注释直接写明"广播消息只有顶层窗口能收到，所以不能用 message-only 窗口"，
    并且同样处理了 WM_TASKBARCREATED 与 WM_DISPLAYCHANGE。

**关于 NOTIFYICON_VERSION_4**：官方文档"强烈建议"用 v4（更好的可访问性、
键盘能打开菜单、支持 GUID 标识）。本模块用的是 **经典版本（不调 NIM_SETVERSION）**，
原因是 pystray 也这么做，且 v4 会改变 lParam 语义（LOWORD 才是事件）并默认
压制标准 tooltip（需要额外 NIF_SHOWTIP）。当前实现已验证可用，暂不切换；
若以后要做键盘无障碍，再按官方文档升级到 v4。
"""

from __future__ import annotations

import ctypes
import os
import threading
import traceback
from ctypes import wintypes

# --------------------------------------------------------------------------- #
# Win32 常量
# --------------------------------------------------------------------------- #
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NULL = 0x0000
WM_COMMAND = 0x0111
WM_DISPLAYCHANGE = 0x007E
WM_APP = 0x8000

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04
NIF_INFO = 0x10

NIM_ADD = 0x00
NIM_MODIFY = 0x01
NIM_DELETE = 0x02
NIM_SETFOCUS = 0x03

MSGFLT_ALLOW = 1

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040
SM_CXSMICON = 49
SM_CYSMICON = 50

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_GRAYED = 0x0001
MF_CHECKED = 0x0008

TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

IDI_APPLICATION = 32512

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    """x64 下 sizeof 应为 976。字段顺序和类型不能改，否则 Shell_NotifyIconW
    会返回失败或者写入越界（后者表现为随机崩溃，极难查）。"""

    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


user32.DefWindowProcW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.WORD
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.LoadImageW.restype = wintypes.HANDLE
user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
]
user32.GetMessageW.restype = ctypes.c_int
user32.ChangeWindowMessageFilterEx.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.DWORD, wintypes.LPVOID
]
user32.ChangeWindowMessageFilterEx.restype = wintypes.BOOL
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.UnregisterClassW.restype = wintypes.BOOL
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


def _icon_path() -> str:
    """图标路径**必须**绝对化：开机自启动 / 安装器拉起时 CWD 不是程序目录。"""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "tray.ico"
    )


class Tray:
    """一个托盘图标 + 右键菜单。

    用法：
        t = Tray("DroidDeck")
        t.add_item("打开面板", open_panel)
        t.add_separator()
        t.add_item("退出", t.stop)
        t.start()          # 非阻塞，自己起线程跑消息循环
        ...
        t.stop()

    线程模型：`start()` 起一个专线程，建窗口、注册图标、跑 GetMessage 循环。
    这个线程**只做这一件事**，任何业务代码都不许在它上面跑——一旦被阻塞，
    图标就点不动。
    """

    def __init__(self, tooltip: str = "DroidDeck", icon_path: str | None = None):
        self.tooltip = tooltip
        self._icon_path = icon_path or _icon_path()
        self._items: list[dict] = []
        self._hwnd = None
        self._hicon = None
        self._nid = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stopping = False
        self._class_name = f"DroidDeckTray_{os.getpid()}"
        self._wndproc_ref = None                        # 坑 2：必须留引用
        self._taskbar_created = 0
        self._hmenu = None
        self.on_double_click = None
        self.on_left_click = None

    # ------------------------------------------------------------------ 菜单
    def add_item(self, label, callback=None, checked=None, enabled=True):
        """加一条菜单。

        label    字符串，或 `lambda: "当前状态"` 这样的**可调用对象**——
                 菜单每次右键时重建，所以动态文字天然就是实时的，
                 不需要 pystray 那种 `lambda i: ...` 的间接写法。
        callback 点击回调；传 None 表示"只显示不可点"（用于状态行）。
        checked  可调用对象，返回 True 时该项前面打勾。
        """
        self._items.append({
            "sep": False, "label": label, "cb": callback,
            "checked": checked, "enabled": enabled,
        })
        return self

    def add_separator(self):
        self._items.append({"sep": True})
        return self

    # ------------------------------------------------------------------ 生命周期
    def start(self, timeout: float = 5.0) -> bool:
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        return self._ready.wait(timeout)

    def stop(self):
        self._stopping = True
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)

    def update_tooltip(self, text: str):
        self.tooltip = text
        if self._nid is not None:
            self._nid.szTip = text
            self._nid.uFlags = NIF_TIP
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))

    def notify(self, title: str, text: str):
        """气泡提示。任务栏被设成"仅显示通知"时可能不弹，属正常。"""
        if self._nid is None:
            return
        nid = self._nid
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = 0x01          # NIIF_INFO
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    # ------------------------------------------------------------------ 内部
    def _load_icon(self):
        cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
        cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
        h = user32.LoadImageW(None, self._icon_path, IMAGE_ICON, cx, cy,
                              LR_LOADFROMFILE)
        if not h:
            # 找不到文件也不让程序挂掉：退化成系统默认图标，至少图标还在
            h = user32.LoadIconW(None, ctypes.c_wchar_p(IDI_APPLICATION))
        return h

    def _build_menu(self):
        hmenu = user32.CreatePopupMenu()
        for idx, it in enumerate(self._items):
            if it["sep"]:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                continue
            label = it["label"]
            if callable(label):
                try:
                    label = label()
                except Exception:
                    label = "(状态读取失败)"
            flags = MF_STRING
            if it["cb"] is None or not it["enabled"]:
                flags |= MF_GRAYED
            if it["checked"] is not None:
                try:
                    if it["checked"]():
                        flags |= MF_CHECKED
                except Exception:
                    pass
            user32.AppendMenuW(hmenu, flags, 1000 + idx, str(label))
        return hmenu

    def set_icon(self, ico_path: str):
        """换图标（状态变色用）。ico 必须是多尺寸，路径必须绝对。"""
        cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
        cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
        h = user32.LoadImageW(None, ico_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        if not h:
            return False
        old = self._hicon
        self._hicon = h
        self._icon_path = ico_path
        if self._nid is not None:
            self._nid.uFlags = NIF_ICON
            self._nid.hIcon = h
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))
        if old:
            try:
                user32.DestroyIcon(old)
            except Exception:
                pass
        return True

    def _show_menu(self):
        hmenu = self._build_menu()
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        # 坑 3：先抢前台，否则点菜单外面不消失
        user32.SetForegroundWindow(self._hwnd)
        cmd = user32.TrackPopupMenu(
            hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
            pt.x, pt.y, 0, self._hwnd, None,
        )
        user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)
        # 菜单关闭后把焦点还给通知区域。
        # 这是官方文档明确写明的用法：NIM_SETFOCUS 用于"图标展示完快捷菜单、
        # 用户按 ESC 取消"之后把焦点交回通知区域，否则键盘焦点会飘在别处。
        if self._nid is not None:
            shell32.Shell_NotifyIconW(NIM_SETFOCUS, ctypes.byref(self._nid))
        if cmd >= 1000:
            idx = cmd - 1000
            if 0 <= idx < len(self._items):
                cb = self._items[idx].get("cb")
                if cb:
                    try:
                        cb()
                    except Exception:
                        traceback.print_exc()

    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            # 坑 1 的另一半：Explorer 重启会广播 TaskbarCreated，收到就重新挂图标
            if self._taskbar_created and msg == self._taskbar_created:
                self._add_icon()
                return 0
            if msg == WM_DISPLAYCHANGE:
                self._refresh_icon_size()
                return 0
            if msg == self._cb_msg:
                if lparam == WM_RBUTTONUP:
                    self._show_menu()
                elif lparam == WM_LBUTTONDBLCLK:
                    if self.on_double_click:
                        self.on_double_click()
                elif lparam == WM_LBUTTONUP:
                    if self.on_left_click:
                        self.on_left_click()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            traceback.print_exc()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _refresh_icon_size(self):
        """分辨率 / 缩放变了要按新的 SM_CXSMICON 重新加载图标。

        不处理的话系统会拉伸旧的位图，图标糊成一团。pystray 也是这么做的
        （它收到 WM_DISPLAYCHANGE 就 hide + show）。
        """
        if self._nid is None:
            return
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
        old = self._hicon
        self._hicon = self._load_icon()
        self._add_icon()
        if old:
            try:
                user32.DestroyIcon(old)
            except Exception:
                pass

    def _add_icon(self):
        if self._nid is None:
            self._nid = NOTIFYICONDATAW()
            self._nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            self._nid.hWnd = self._hwnd
            self._nid.uID = 1
            self._nid.uCallbackMessage = self._cb_msg
        self._nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self._nid.hIcon = self._hicon
        self._nid.szTip = self.tooltip[:127]
        ok = shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid))
        if not ok:
            print(f"[tray] NIM_ADD 失败，err={ctypes.get_last_error()}", flush=True)
        return ok

    def _run(self):
        try:
            hinst = kernel32.GetModuleHandleW(None)
            self._cb_msg = WM_APP + 1

            # 坑 2：把 WNDPROC 存到实例上，防止被 GC 回收
            self._wndproc_ref = WNDPROC(self._on_message)

            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.style = 0
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = self._class_name
            if not user32.RegisterClassExW(ctypes.byref(wc)):
                err = ctypes.get_last_error()
                if err != 1410:          # ERROR_CLASS_ALREADY_EXISTS 可忽略
                    print(f"[tray] RegisterClassEx 失败 err={err}", flush=True)
                    return

            # 坑 1：普通顶层窗口（WS_POPUP，不显示），不是 message-only 窗口
            self._hwnd = user32.CreateWindowExW(
                0, self._class_name, "DroidDeck", 0x80000000,   # WS_POPUP
                0, 0, 0, 0, None, None, hinst, None,
            )
            if not self._hwnd:
                print(f"[tray] CreateWindowEx 失败 err={ctypes.get_last_error()}",
                      flush=True)
                return

            self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
            # 提权运行时 UIPI 会拦掉低权限进程发来的广播，TaskbarCreated 也收不到，
            # 表现就是"以管理员身份跑过一次之后，Explorer 重启图标就再也不回来了"。
            # pystray 在 Vista+ 上也显式做了这一步。
            if self._taskbar_created:
                try:
                    user32.ChangeWindowMessageFilterEx(
                        self._hwnd, self._taskbar_created, MSGFLT_ALLOW, None)
                except Exception:
                    pass
            self._hinst = hinst
            self._hicon = self._load_icon()
            self._add_icon()
            self._ready.set()

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            traceback.print_exc()
            self._ready.set()
        finally:
            # 坑 5：一定要删图标，否则进程退出后任务栏留幽灵
            if self._nid is not None:
                try:
                    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
                except Exception:
                    pass
                self._nid = None
            if self._hicon:
                try:
                    user32.DestroyIcon(self._hicon)
                except Exception:
                    pass
                self._hicon = None
            # 注销窗口类。进程马上要退出了，不注销也不会崩，但类名里带 pid，
            # 长驻进程反复重建托盘时会累积注册失败（ERROR_CLASS_ALREADY_EXISTS）。
            if getattr(self, "_hinst", None):
                try:
                    user32.UnregisterClassW(self._class_name, self._hinst)
                except Exception:
                    pass
            self._hwnd = None
