# -*- coding: utf-8 -*-
"""创建 Windows 快捷方式（.lnk）。

为什么不引 pywin32：runtime 里没装，而且为了一个快捷方式多带一个几十 MB 的包不值。
这里直接用 ctypes 调 COM 的 IShellLinkW + IPersistFile，标准库就够。

裸 vtable 索引（前 3 个是 IUnknown：QueryInterface/AddRef/Release）：
  IShellLinkW   : SetDescription=7  SetWorkingDirectory=9  SetArguments=11
                  SetIconLocation=17  SetPath=20
  IPersistFile  : Save=6
"""
import ctypes
import os
from ctypes import POINTER, byref, c_int, c_void_p, c_wchar_p

ole32 = ctypes.oledll.ole32

CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
IID_IPersistFile = "{0000010B-0000-0000-C000-000000000046}"


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString(c_wchar_p(text), byref(g))
    return g


def create(lnk_path, target, args="", workdir="", icon="", desc=""):
    """创建一个指向 target 的快捷方式。成功返回 True。"""
    ole32.CoInitialize(None)
    p_link = c_void_p()
    hr = ole32.CoCreateInstance(byref(_guid(CLSID_ShellLink)), None, 1,
                                byref(_guid(IID_IShellLinkW)), byref(p_link))
    if hr != 0 or not p_link:
        raise OSError("CoCreateInstance 失败 hr=0x%08X" % (hr & 0xFFFFFFFF))

    vt = ctypes.cast(p_link.value, POINTER(POINTER(c_void_p)))[0]

    def fn(index, *types):
        return ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(vt[index])

    if desc:
        fn(7, c_wchar_p)(p_link, desc)
    if workdir:
        fn(9, c_wchar_p)(p_link, workdir)
    if args:
        fn(11, c_wchar_p)(p_link, args)
    if icon and os.path.exists(icon):
        fn(17, c_wchar_p, c_int)(p_link, icon, 0)
    fn(20, c_wchar_p)(p_link, target)          # SetPath 必须最后设

    # 取 IPersistFile 再保存
    qi = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, POINTER(GUID),
                            POINTER(c_void_p))(vt[0])
    p_file = c_void_p()
    if qi(p_link, byref(_guid(IID_IPersistFile)), byref(p_file)) != 0 or not p_file:
        raise OSError("QueryInterface(IPersistFile) 失败")

    pvt = ctypes.cast(p_file.value, POINTER(POINTER(c_void_p)))[0]
    save = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p, c_int)(pvt[6])
    if save(p_file, lnk_path, 1) != 0:
        raise OSError("IPersistFile::Save 失败")

    return os.path.exists(lnk_path)


def desktop_path():
    """桌面目录（优先用系统 API，拿不到就退回 USERPROFILE\\Desktop）"""
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("用法: shortcut.py <lnk路径> <目标exe> [参数] [工作目录]")
        sys.exit(1)
    ok = create(sys.argv[1], sys.argv[2],
                sys.argv[3] if len(sys.argv) > 3 else "",
                sys.argv[4] if len(sys.argv) > 4 else "")
    print("OK" if ok else "失败")
