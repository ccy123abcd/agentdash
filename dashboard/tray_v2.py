# -*- coding: utf-8 -*-
"""AGENT 看板 · 托盘 v2（纯 Win32 实现）

和 tray.py 的关系：
  tray.py       = 原来的 pystray 版，业务逻辑（服务监督、开机自启、防火墙、
                  录音设备重设、ZoomCam）都在里面，直接 **import 复用**。
  tray_win.py   = 新的 Win32 托盘控件（ctypes 调 Shell_NotifyIconW，零依赖）。
  本文件        = 只做"展示层替换"：把 tray.py 那套能力挂到新控件上。

为什么要换掉 pystray：
  1. pystray 依赖 Pillow，且自己管一套线程/消息循环，出问题时很难定位
     ——"图标在但点不动"就是典型症状。
  2. 它的菜单只能通过 `lambda i: ...` 间接拿动态值，状态刷新有延迟。
     新控件在**每次右键时重建菜单**，显示的一定是当下状态。
  3. 图标换色要重新构造 pystray.Icon，新控件直接 NIM_MODIFY 换句柄。

本次新增的两个健壮性改动：
  - 状态探测分两级：`/api/ping`（不鉴权、极快）决定"服务是否活着"，
    `/api/stats`（要现读音量设备、可能 3 秒以上）只用来补充摄像头信息，
    且失败时**保留上次结果、不把图标点红**。原版一次超时就翻红，观感像"一直出错"。
  - 服务存活判断改用 2 秒超时（原版 0.4 秒，在 GIL 被占时容易误判成"服务不在了"，
    于是疯狂重启 server.py —— 日志里那一串"尝试重启"就是这么来的）。

用法：双击 启动托盘v2.bat，或
      pythonw.exe dashboard\tray_v2.py
"""

import ctypes
import json
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

DASH = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(DASH)
if DASH not in sys.path:
    sys.path.insert(0, DASH)

import tray as legacy                      # noqa: E402  复用业务逻辑
import adb_port                            # noqa: E402  v0.39：adb 控制端口 15037
import i18n                                # noqa: E402  v1.04：托盘版本项中英文案
import portcfg                              # noqa: E402  v1.52：端口可能自动换
import updater                             # noqa: E402  v1.04：只读更新状态，不在此下载
from tray_win import Tray                  # noqa: E402

LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "tray-v2.log")
ICON_DIR = os.path.join(DASH, "tray_icons")
LOCK_PORT = 38995                          # v2 自己的单实例锁（旧版是 38996）
LEGACY_LOCK = 38996

os.makedirs(LOG_DIR, exist_ok=True)

log = logging.getLogger("tray2")
log.setLevel(logging.INFO)
_h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=512 * 1024,
                                          backupCount=2, encoding="utf-8")
_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
log.addHandler(_h)


def _hook(exc_type, exc, tb):
    """pythonw 下没有控制台，异常必须落盘，否则就是"闪退消失"。"""
    log.error("未捕获异常", exc_info=(exc_type, exc, tb))


sys.excepthook = _hook
threading.excepthook = lambda a: log.error(
    "线程异常", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

COLORS = {
    "ok":   (63, 185, 80),      # 绿：手机在推流
    "part": (210, 153, 34),     # 黄：服务在，手机没连
    "off":  (248, 81, 73),      # 红：服务没响应
}


# ------------------------------------------------------------------ 图标
def _draw(color, size):
    """状态灯：**实心圆 + 同色系深一点的描边**（方案 A2）。

    设计依据（2026-11-05 对比实测）：
      托盘图标只有 16×16，这个尺寸只够承载一个信号 —— 颜色。
      所以颜色必须占满可见像素，不能拿一半去画白色图形（试过"彩色方块+白手机"，
      白块吃掉一半面积，绿底被压成绿框，观感明显弱于纯色圆点）。
      描边不用黑色：黑环在**浅色任务栏**上会抢戏，第一眼看到的是黑圈不是颜色。
      改用同色系深 45% 的描边，深色任务栏上几乎不可见（等于纯圆点），
      浅色任务栏上也有轮廓，两头都不吃亏。

    两个图像处理上的坑（都踩过）：
      LANCZOS 缩图会在白压彩底处振铃（内侧一圈亮边，像发光塑料）→ 必须用 BOX；
      小尺寸不能画细描边，16px 下会被缩没 → 描边宽度按 7% 且至少 2 个超采样像素。
    """
    from PIL import Image, ImageDraw
    SS = 8
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    dark = tuple(max(0, int(v * 0.55)) for v in color)
    d.ellipse([0, 0, s - 1, s - 1], fill=dark + (255,))
    ring = max(2, int(s * 0.07))
    d.ellipse([ring, ring, s - 1 - ring, s - 1 - ring], fill=color + (255,))
    return img.resize((size, size), Image.BOX)


def ensure_icons():
    """生成三种状态图标，缺失才生成（首次启动约 0.2 秒）。"""
    os.makedirs(ICON_DIR, exist_ok=True)
    sizes = [16, 20, 24, 32, 48, 64]
    out = {}
    for key, rgb in COLORS.items():
        path = os.path.join(ICON_DIR, "state-%s.ico" % key)
        out[key] = path
        if os.path.exists(path):
            continue
        frames = [_draw(rgb, n) for n in sizes]
        frames[-1].save(path, format="ICO", sizes=[(n, n) for n in sizes],
                        append_images=frames[:-1])
        log.info("生成图标 %s" % path)
    return out


# ------------------------------------------------------------------ 探测
def ping(timeout=2.0):
    """极快、不鉴权，用来判断服务活着没有。"""
    try:
        # v1.52：端口现读，服务换端口后这里立刻跟上
        with OPENER.open("http://127.0.0.1:%d/api/ping" % portcfg.read(),
                         timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("ok") is True
    except Exception:
        return False


def read_mic():
    """直接读麦克风进程写出的状态文件，比走 HTTP 快得多。"""
    try:
        p = os.path.join(ROOT, "mic", "mic.status.json")
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - float(d.get("ts") or 0) > 6:
            return {"on": False, "error": "进程无响应"}
        return d
    except Exception:
        return {}


_CAM = {"fps": 0.0, "on": False, "link": "", "at": 0.0}

# ---- v0.27：手机端安装引导 --------------------------------------------------
# autoinstall.py（跑在 server.py 里）每 30 秒巡检一次 adb，把结果写到这个文件。
# 托盘只读它，不自己调 adb，避免两个进程抢同一个 adb server。
AUTOINSTALL_STATE = os.path.join(LOG_DIR, "autoinstall.json")
SETUP_HINT_FLAG = os.path.join(LOG_DIR, "setup_hint.json")
# v1.52：这两个是 import 期算好的常量，取 legacy.PORT（= portcfg.read()）的初值；
# 菜单里现开页面走 legacy.dash_url()，那边是每次现读的。
SETUP_URL = "http://127.0.0.1:%d/setup" % legacy.PORT
# v0.40：PC 端主界面。带 ?k= 页面才会拉实时状态（免 token 打开时只显示说明）。
DESKTOP_URL = "http://127.0.0.1:%d/desktop?k=%s" % (legacy.PORT, legacy.TOKEN)

_PHONE_TEXT = {
    "starting":      "手机端：正在检测",
    "no_device":     "手机端：未连接 USB",
    "unauthorized":  "手机端：请在手机上允许 USB 调试",
    "installed":     "手机端：已安装",
    "failed":        "手机端：安装失败，点菜单重试",
    "missing":       "手机端：缺少组件（adb / APK）",
}


# ---- v1.04：托盘版本项 / v1.37：整个菜单 -----------------------------------
# v1.37 起语言唯一来源 = 服务端 CONFIG.lang（apps.json），与 legacy tray.py
# 共用同一个 tray_locale()：托盘切 → 手机/看板跟着变，手机切 → 托盘跟着变。
# 只有读不到 apps.json 时才回退到 Windows 显示语言。
def _tray_ui():
    return i18n.ui_strings(legacy.tray_locale())


def _T(key):
    return _tray_ui().get(key, key)


def _lang_label():
    return _T("tray_lang_zh") if legacy.tray_locale() == "zh" else _T("tray_lang_en")


def _toggle_language():
    nxt = "en" if legacy.tray_locale() == "zh" else "zh"
    try:
        _post_update("/api/config", {"lang": nxt})
        log.info("托盘切换语言 -> %s" % nxt)
    except Exception:
        log.error("托盘切换语言失败", exc_info=True)


def _confirm(text, title="AgentDash"):
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, 0x24) == 6
    except Exception:
        return False


def _post_update(path, body=None):
    """POST 到本地看板。body 缺省 {}；v1.37 起语言切换也走这条路（带 X-Token）。"""
    url = "http://127.0.0.1:%d%s" % (portcfg.read(), path)
    data = json.dumps(body if body is not None else {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"X-Token": legacy.TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8", "ignore") or "{}")


def _update_line():
    U = _tray_ui()
    s = updater.state()
    cur = s.get("current") or "v?.??"
    st = s.get("status")
    v = s.get("latest") or ""
    p = s.get("percent") or 0
    if st == "available":
        return "%s · %s" % (cur, U["upd_msg_available"].format(v=v))
    if st == "downloading":
        return "%s · %s" % (cur, U["upd_msg_downloading"].format(p=p))
    if st == "downloaded":
        return "%s · %s" % (cur, U["upd_msg_downloaded"].format(v=v))
    if st == "error":
        return "%s · %s" % (cur, U["upd_msg_error"])
    if st == "installing":
        return "%s · %s" % (cur, U["upd_msg_installing"])
    if st == "latest":
        return "%s · %s" % (cur, U["upd_msg_latest"])
    return "%s · %s" % (cur, U["upd_msg_unavailable"])


def _update_click():
    U = _tray_ui()
    s = updater.state()
    st = s.get("status")
    if st in ("downloading", "installing"):
        return
    if st == "downloaded":
        if _confirm(U["upd_confirm_install"].format(v=s.get("latest") or "")):
            try:
                _post_update("/api/update/install")
            except Exception as e:
                log.error("install request failed: %s" % e)
        return
    if st in ("latest", "unavailable"):
        s = updater.check(force=True)
        st = s.get("status")
    if st in ("available", "error"):
        mb = (s.get("manifest") or {}).get("size", 0) / 1048576.0
        if _confirm(U["upd_confirm_download"].format(
                v=s.get("latest") or "", mb="%.1f" % mb)):
            try:
                _post_update("/api/update/download")
            except Exception as e:
                log.error("download request failed: %s" % e)


def _update_check_loop():
    while True:
        try:
            updater.check(force=True)
        except Exception:
            pass
        time.sleep(6 * 3600)



def phone_state():
    try:
        with open(AUTOINSTALL_STATE, encoding="utf-8") as f:
            d = json.load(f)
        return str(d.get("state") or "starting"), str(d.get("serial") or "")
    except Exception:
        return "starting", ""


def phone_line():
    st, serial = phone_state()
    s = _PHONE_TEXT.get(st, "手机端：状态未知")
    if st == "installed" and serial:
        s += "（%s）" % serial[:12]
    return s


def refresh_stats():
    """慢接口：只用来补摄像头信息。失败**保留上次结果**，不影响图标颜色。"""
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/stats" % portcfg.read(),
            headers={"X-Token": legacy.TOKEN})
        with OPENER.open(req, timeout=8.0) as r:
            d = json.loads(r.read().decode("utf-8"))
        cam = (d.get("health") or {}).get("cam") or {}
        _CAM["on"] = bool(cam.get("on"))
        _CAM["fps"] = float(cam.get("fps") or 0)
        _CAM["link"] = (cam.get("link") or "").lower()
        _CAM["at"] = time.time()
    except Exception:
        pass


def describe(mic):
    parts = []
    if mic.get("on"):
        s = "麦克风 启用"
        # 麦克风状态文件里没有 link 字段，连接方式是摄像头那侧报的（同一条链路）
        link = _CAM["link"] or (mic.get("link") or "")
        if link in ("usb", "wifi"):
            s += "（USB）" if link == "usb" else "（WiFi）"
        if mic.get("lat_total"):
            s += " %dms" % mic["lat_total"]
        parts.append(s)
    elif mic.get("error"):
        parts.append("麦克风 " + str(mic["error"]))
    else:
        parts.append("麦克风 停用")
    if _CAM["on"] and _CAM["fps"] > 0.5:
        parts.append("摄像头 %.0ffps" % _CAM["fps"])
    return " · ".join(parts)


# ------------------------------------------------------------------ 开机自启
# 注意：不能直接用 legacy.autostart_set —— 它写的是 tray.py 的路径，
# 那样下次开机会把旧托盘拉起来，v2 反而没了。这里自己写一份。
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "AgentDash"


def _autostart_cmd():
    return '"%s" "%s"' % (os.path.normpath(legacy.PYW),
                          os.path.normpath(os.path.join(DASH, "tray_v2.py")))


def autostart_get():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v = str(winreg.QueryValueEx(k, RUN_NAME)[0]).lower()
        return "tray" in v          # 指向任何一版托盘都算"已开启"
    except Exception:
        return False


def autostart_set(on):
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _autostart_cmd())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        log.info("开机自启 -> %s" % on)
        return True
    except Exception:
        log.error("写自启项失败", exc_info=True)
        return False


def repoint_autostart():
    """原来指向 tray.py 的自启项，改指到 v2，否则下次开机会退回旧版。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v = str(winreg.QueryValueEx(k, RUN_NAME)[0])
    except Exception:
        return
    if "tray_v2" in v.lower():
        return
    if "tray.py" in v.lower():
        autostart_set(True)
        log.info("自启项已从旧托盘改指到 tray_v2")


# ------------------------------------------------------------------ 单实例
def take_lock():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        return None


def legacy_tray_pid():
    """旧托盘占着 38996 就返回它的 pid。"""
    try:
        import psutil
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == LEGACY_LOCK and c.status == "LISTEN":
                return c.pid
    except Exception:
        log.warning("探测旧托盘失败", exc_info=True)
    return None


def stop_legacy_tray(pid):
    """让旧托盘退出。它只是 UI + 监督层，server.py 用 BREAKAWAY 起的不受影响；
    万一受影响了，下面的看门狗会在几秒内把 server.py 重新拉起来。"""
    try:
        import psutil
        p = psutil.Process(pid)
        log.info("结束旧托盘 pid=%s" % pid)
        p.terminate()
        try:
            p.wait(4)
        except Exception:
            p.kill()
        return True
    except Exception:
        log.error("结束旧托盘失败", exc_info=True)
        return False


# ------------------------------------------------------------------ 主流程
def main():
    log.info("========== 托盘 v2 启动 ==========")

    lock = take_lock()
    if lock is None:
        log.info("已有一个 v2 托盘在跑，直接打开看板")
        webbrowser.open(legacy.dash_url())
        return 0

    old = legacy_tray_pid()
    if old:
        stop_legacy_tray(old)
        time.sleep(1.2)

    repoint_autostart()

    icons = ensure_icons()
    tray = Tray("AGENT 看板", icon_path=icons["off"])

    # 服务监督沿用旧版逻辑，只把存活判断的超时放宽到 2 秒
    class Server(legacy.Server):
        def alive(self):
            if self.own and self.proc is not None:
                return self.proc.poll() is None
            return legacy.port_alive(timeout=2.0)

    srv = Server()
    srv.start()
    threading.Thread(target=srv.watchdog, daemon=True).start()

    state = {"key": "off", "text": "启动中…"}

    # ---------------- 菜单动作 ----------------
    def open_desktop():
        """v0.40：主界面把 12 个菜单项逐条讲清楚，新用户先看这个。"""
        webbrowser.open(DESKTOP_URL)

    def open_dash():
        webbrowser.open(legacy.dash_url())

    def open_setup():
        """v0.27：只装了电脑端的用户，用这个菜单看「还差手机端」的说明和本地 APK 下载。"""
        webbrowser.open(SETUP_URL)

    def allow_pair():
        """v1.61：开 2 分钟配对窗口，让新手机/浏览器能连。已配对设备不用点这个。"""
        try:
            url = "http://127.0.0.1:%d/api/pair/open" % portcfg.read()
            with OPENER.open(url, timeout=5) as r:
                r.read()
            U = _tray_ui()
            tray.notify("AgentDash", U.get("pair_done", "配对窗口已开启 2 分钟，请在手机上完成连接。"))
        except Exception:
            log.warning("开配对窗口失败", exc_info=True)

    def open_license():
        """v0.28：授权面板只在电脑浏览器渲染（APK 里没有），托盘直接带到设置页。"""
        webbrowser.open(legacy.dash_url() + "#settings")

    def open_buy():
        """v1.01：一步直达付款页。以前要先开设置页再点「购买 Pro」，两步；
        免费用户想付钱找不到入口时，这一项就是最短路径。带本机设备码方便对账。"""
        try:
            import license_core
            webbrowser.open(license_core.buy_url())
        except Exception:
            log.exception("open_buy failed")
            webbrowser.open("https://buy.stripe.com/3cI9AU1KV1H22qB3zk2kw00")

    def retry_install():
        """手动触发一次自动安装巡检；adb 设备刚授权时不用等下一个 30 秒。"""
        def _go():
            try:
                sys.path.insert(0, DASH)
                import autoinstall
                r = autoinstall.once()
                log.info("手动安装手机端 -> %s" % r)
            except Exception:
                log.error("手动安装手机端失败", exc_info=True)
        threading.Thread(target=_go, daemon=True).start()
        webbrowser.open(SETUP_URL)

    def copy_url():
        try:
            subprocess.run(["cmd", "/c", "clip"],
                           input=legacy.dash_url().encode("utf-16le"),
                           creationflags=legacy.NO_WINDOW, check=False)
            log.info("已复制地址")
        except Exception:
            log.error("复制失败", exc_info=True)

    def do_restart():
        srv.restart()

    def open_logs():
        try:
            os.startfile(LOG_DIR)
        except Exception:
            log.error("打开日志失败", exc_info=True)

    def usb_tether():
        if not os.path.exists(legacy.ADB):
            legacy.msgbox("找不到 adb：\n%s" % legacy.ADB)
            return
        try:
            r = subprocess.run(
                [legacy.ADB, "shell", "am", "start", "-a",
                 "android.settings.TETHER_SETTINGS"],
                capture_output=True, timeout=8, creationflags=legacy.NO_WINDOW)
            out = (r.stdout + r.stderr).decode("utf-8", "ignore").strip()
            log.info("USB共享页 rc=%s adb端口=%s %s" % (r.returncode, adb_port.PORT, out[:120]))
            if r.returncode != 0 or "rror" in out:
                legacy.msgbox("手机上没打开。请确认：\n"
                              "1) 数据线已插\n2) 手机上点了「允许USB调试」\n\n%s"
                              % out[:200])
        except Exception as e:
            log.error("打开USB共享页失败", exc_info=True)
            legacy.msgbox("打开失败：%s" % e)

    def audio_fix():
        if not os.path.exists(legacy.AUDIO_ROUTE):
            legacy.msgbox("找不到 audio_route.py")
            return
        try:
            r = subprocess.run([legacy.PYW, legacy.AUDIO_ROUTE, "set", "CABLE"],
                               capture_output=True, timeout=20,
                               creationflags=legacy.NO_WINDOW)
            out = (r.stdout or b"").decode("utf-8", "ignore").strip()
            log.info("重设录音设备 rc=%s\n%s" % (r.returncode, out))
            legacy.msgbox("默认录音设备已重设为 CABLE Output。\n\n"
                          "如果某个软件还是认不到，重启那个软件即可。\n\n"
                          + out[-400:])
        except Exception as e:
            log.error("重设录音设备失败", exc_info=True)
            legacy.msgbox("重设失败：%s" % e)

    def firewall_fix():
        import ctypes
        cmds = ("netsh advfirewall firewall delete rule name=\"AGENT-DASH-TCP\" >nul 2>&1 & "
                "netsh advfirewall firewall add rule name=\"AGENT-DASH-TCP\" dir=in "
                "action=allow protocol=TCP localport=8865 profile=any & "
                "netsh advfirewall firewall delete rule name=\"AGENT-DASH-UDP\" >nul 2>&1 & "
                "netsh advfirewall firewall add rule name=\"AGENT-DASH-UDP\" dir=in "
                "action=allow protocol=UDP localport=8866 profile=any & "
                "netsh advfirewall firewall delete rule name=\"python.exe\" "
                "dir=in profile=public")
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", "cmd.exe", "/c " + cmds, None, 0)
            log.info("防火墙放行 rc=%s" % rc)
            if rc <= 32:
                legacy.msgbox("需要管理员权限，操作被取消了。")
        except Exception:
            log.error("防火墙放行失败", exc_info=True)

    def port_fix():
        """v1.52：8865 被 Windows 保留段独占（WinError 10013）时的自愈入口。

        为什么要从托盘起、而不是从 server 里起：Agent 自己的进程常常不在交互
        会话里，ShellExecute 的 runas 会被系统直接拒（返回 5）。托盘是用户自己
        双击起来的，在交互会话里，弹 UAC 是正常的 —— 用户点「是」，脚本把动态
        端口范围恢复默认并重启 winnat，这里再自动重启一次服务，8865 就回来了。

        修完不用用户自己去点「重启服务」：后台线程盯着 8865 一旦能绑就重启。
        """
        import ctypes
        bat = os.path.join(ROOT, "tools", "fix_port_reserve.bat")
        if not os.path.exists(bat):
            legacy.msgbox("找不到 tools\\fix_port_reserve.bat，安装可能不完整。")
            return
        try:
            # 用 cmd /k 保留窗口，用户能看到 [1/5]~[5/5] 的过程和结果
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", "cmd.exe", '/c ""%s""' % bat, None, 1)
            log.info("修复端口占用 ShellExecute rc=%s" % rc)
            if rc <= 32:
                legacy.msgbox("需要管理员权限，操作被取消了。\n"
                              "端口没修，看板会继续用备选端口（手机端照样能连）。")
                return
        except Exception:
            log.error("修复端口占用失败", exc_info=True)
            return

        def wait_then_restart():
            # 最长等 3 分钟：用户可能还在看 UAC 提示或读输出
            for _ in range(60):
                time.sleep(3)
                if portcfg.bindable(portcfg.BASE)[0]:
                    log.info("8865 已可绑定，重启服务回默认端口")
                    try:
                        srv.restart()
                        time.sleep(4)
                        tray.notify("AgentDash", "端口已修复，看板已回到 %d"
                                    % portcfg.BASE)
                    except Exception:
                        log.warning("修完重启服务失败", exc_info=True)
                    return
            log.info("等待超时：8865 仍不可绑，保留备选端口 %d" % portcfg.read())

        threading.Thread(target=wait_then_restart, name="port-fix-wait",
                         daemon=True).start()

    def toggle_auto():
        autostart_set(not autostart_get())

    def do_quit():
        log.info("用户退出")
        srv.stop()
        tray.stop()

    # ---------------- 菜单 ----------------
    tray.add_item(lambda: state["text"], None)          # 状态行，灰显
    tray.add_item(lambda: phone_line(), None)           # v0.27 手机端安装状态，右键时实时重建
    tray.add_item(lambda: _update_line(), _update_click)  # v1.04 版本 / 更新（双语）
    tray.add_separator()
    # v1.37：菜单文案一律走 i18n（用 lambda，右键重建菜单时按当前语言取最新值）
    tray.add_item(lambda: _T("tray_home"), open_desktop)  # v0.40 → /desktop
    tray.add_item(lambda: _T("desk_m1"), open_dash)
    tray.add_item(lambda: _T("desk_m2"), open_setup)      # v0.27 → /setup
    tray.add_item(lambda: _T("lic_buy"), open_buy)        # v1.01 直达付款页
    tray.add_item(lambda: _T("desk_m3"), open_license)    # v0.28 → 电脑端设置页
    tray.add_item(lambda: _T("desk_m4"), copy_url)
    tray.add_item(lambda: _T("desk_m5"), usb_tether)
    tray.add_item(lambda: _T("desk_pair"), allow_pair)    # v1.61 配对窗口（安全）
    tray.add_separator()
    tray.add_item(lambda: _T("desk_m6"), do_restart)
    tray.add_item(lambda: _T("desk_m7"), retry_install)   # v0.27 不用等 30 秒巡检
    tray.add_item(lambda: _T("desk_m8"), open_logs)
    tray.add_item(lambda: _T("desk_m9"), audio_fix)
    tray.add_item(lambda: _T("desk_m10"), firewall_fix)
    # v1.52：只有 8865 真的被系统保留段独占时才出现这一项 —— 没这毛病的人
    # 不该在菜单里看到「修端口」，否则只会多一个不敢点的按钮。
    if portcfg.reserved_hint():
        tray.add_item(lambda: _T("desk_m13"), port_fix)
    tray.add_item(lambda: _T("desk_m11"), toggle_auto, checked=autostart_get)
    tray.add_item(lambda: _lang_label(), _toggle_language)  # v1.37 语言切换
    tray.add_separator()
    tray.add_item(lambda: _T("desk_m12"), do_quit)
    tray.on_double_click = open_desktop      # v0.40：双击先给说明页，不再是裸看板

    if not tray.start():
        log.error("托盘没能就绪")
        return 1
    log.info("托盘已就绪")
    threading.Thread(target=_update_check_loop, name="tray-update-check",
                     daemon=True).start()

    # ---------------- v0.27：首次启动主动提示 ----------------
    # 只装了电脑端的用户，托盘图标除了绿点不会告诉他任何事；开机弹一次引导。
    # 用标记文件保证「一辈子只弹一次」，自用版天天开机不会被反复打扰。
    def startup_hint():
        if os.path.exists(SETUP_HINT_FLAG):
            return
        for _ in range(20):                 # 等 server.py 起来，最多 20 秒
            if ping():
                break
            time.sleep(1)
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(SETUP_HINT_FLAG, "w", encoding="utf-8") as f:
                json.dump({"shown": True, "ts": int(time.time())}, f)
        except Exception:
            pass
        # 手机端已经装好就没必要提示；文案保持中性，装过的人看到也不别扭
        st, _ = phone_state()
        if st == "installed":
            log.info("首次提示跳过：手机端已安装")
            return
        try:
            tray.notify(
                "AgentDash 电脑端已启动",
                "还差手机端：USB 连上手机并允许 USB 调试即可自动安装；"
                "或右键托盘 →「安装手机端（引导）」。")
            log.info("已弹出首次安装引导气泡")
        except Exception:
            log.warning("弹气泡失败", exc_info=True)

    threading.Thread(target=startup_hint, daemon=True).start()

    # ---------------- 状态轮询 ----------------
    def poll():
        miss = 0
        last_stats = 0.0
        seen = {}                      # 图标文件 mtime，用于热重载
        while True:
            try:
                alive = ping()
            except Exception:
                alive = False

            if alive:
                miss = 0
                mic = read_mic()
                if time.time() - last_stats > 5:
                    last_stats = time.time()
                    threading.Thread(target=refresh_stats, daemon=True).start()
                key = "ok" if (mic.get("on") or (_CAM["on"] and _CAM["fps"] > 0.5)) \
                    else "part"
                text = describe(mic)
            else:
                # 连错 2 次才判死：单次超时很常见（服务正在做全量系统采集）
                miss += 1
                if miss >= 2:
                    key, text = "off", "服务没响应"
                else:
                    key, text = state["key"], state["text"]

            if key != state["key"]:
                log.info("状态 %s -> %s | %s" % (state["key"], key, text))
                state["key"] = key
                try:
                    tray.set_icon(icons[key])
                except Exception:
                    log.warning("换图标失败", exc_info=True)
            state["text"] = text
            # 图标文件被替换过就重载一次。改图标不用重启托盘了。
            try:
                m = os.path.getmtime(icons[state["key"]])
                if seen.get(state["key"]) != m:
                    seen[state["key"]] = m
                    tray.set_icon(icons[state["key"]])
            except Exception:
                pass
            try:
                tray.update_tooltip("AGENT 看板\n" + text)
            except Exception:
                pass
            time.sleep(3)

    threading.Thread(target=poll, daemon=True).start()

    # 等托盘线程结束（点"退出"或窗口被销毁）
    while tray._hwnd is not None:
        time.sleep(0.4)
    log.info("========== 托盘 v2 退出 ==========")
    return 0


if __name__ == "__main__":
    # v0.47F：pythonw 没有控制台，托盘一旦崩在 main() 里就什么都看不到
    # （双击后"什么都没发生"就是这个）。任何未捕获异常都落盘 logs/tray-crash.log。
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(os.path.join(LOG_DIR, "tray-crash.log"), "a",
                      encoding="utf-8") as _f:
                _f.write("\n===== %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
                _f.write(traceback.format_exc())
        except Exception:
            pass
        raise
