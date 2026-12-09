# -*- coding: utf-8 -*-
"""AGENT 看板 · 托盘程序（以后就点这一个）

为什么是托盘：以前要靠 7 个 BAT，双击会闪黑窗口，出错也看不到提示。

三条设计原则，都是踩过的坑：

1. **pythonw 下没有控制台，任何异常都是静默死亡。**
   所以这里装了全局 excepthook，所有错误写 logs/tray.log。
   上一版"托盘一闪就没了"，就是因为没日志，根本不知道死在哪儿。

2. **托盘只管显示和控制，真正干活的 server.py 跑成独立子进程。**
   托盘自己崩了，服务还在跑，看板照样能用 —— 不至于全没。
   反过来托盘活着而服务挂了，会自动拉起来（带退避，不会疯狂重启）。

3. **启动前先探 8865。** 已经在跑就不再起第二个，避免端口冲突。

用法：双击桌面「AGENT 看板」，托盘出现一个圆点。
     绿=手机在推流，黄=服务在但手机没连，红=服务没响应。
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
import winreg

# v0.39：adb 控制端口统一 15037（import 时写 os.environ，subprocess 继承）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adb_port                                  # noqa: E402

# ---------------------------------------------------------------- 路径
DASH = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(DASH)
PROJ = ROOT
if DASH not in sys.path:
    sys.path.insert(0, DASH)
import i18n                                      # noqa: E402  v1.37：菜单不再硬编码中文
import portcfg                                   # noqa: E402  v1.52：端口可能自动换
PYW = os.path.join(ROOT, "runtime", "python", "pythonw.exe")
SERVER = os.path.join(DASH, "server.py")
LOG_DIR = os.path.join(PROJ, "logs")
TRAY_LOG = os.path.join(LOG_DIR, "tray.log")
ICO = os.path.join(DASH, "agent.ico")

NO_WINDOW = 0x08000000
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "AgentDash"
# v1.52：端口不再写死。8865 被 Windows 保留段独占时 server 会退到备选端口并写
# dashboard/.port，这里 import 时读一次拿初值，探活/开网页/杀端口时再实时读，
# 避免「服务在 18865、托盘还在敲 8865」把好好的服务判死再 kill 掉。
PORT = portcfg.read()
LOCK_PORT = 38996       # 单实例锁：第二次双击不会再开一个托盘
ZOOMCAM_PY = os.path.join(ROOT, "zoomcam", "zoomcam.py")
ZOOMCAM_LOCK = 38999    # zoomcam.py 自己的单实例锁端口
ADB = os.path.join(ROOT, "platform-tools", "adb.exe")
AUDIO_ROUTE = os.path.join(ROOT, "tools", "audio_route.py")

os.makedirs(LOG_DIR, exist_ok=True)

log = logging.getLogger("tray")
log.setLevel(logging.INFO)
_h = logging.handlers.RotatingFileHandler(TRAY_LOG, maxBytes=512 * 1024,
                                          backupCount=2, encoding="utf-8")
_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
log.addHandler(_h)


def _hook(exc_type, exc, tb):
    """pythonw 下没控制台，异常必须落盘，否则就是"闪退消失" """
    log.error("未捕获异常", exc_info=(exc_type, exc, tb))
    sys.__excepthook__(exc_type, exc, tb)


sys.excepthook = _hook
threading.excepthook = lambda a: log.error(
    "线程异常 %s" % getattr(a, "thread", "?"), exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


# ---------------------------------------------------------------- 小工具

def msgbox(text, title="AGENT 看板", flags=0x40):
    """0x40 = MB_ICONINFORMATION"""
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        log.info("msgbox: %s" % text)


def port_alive(port=None, timeout=0.4):
    # v1.52：默认值改成 None，每次调用现读 —— 服务换端口后立刻跟上
    if port is None:
        port = portcfg.read()
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def read_token():
    try:
        with open(os.path.join(DASH, "apps.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("token", "")
    except Exception:
        log.warning("读 apps.json 失败", exc_info=True)
        return ""


TOKEN = read_token()

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---- v1.37：托盘菜单跟语言走 ----------------------------------------------
def tray_locale():
    """语言唯一来源 = 服务端 CONFIG.lang（apps.json），不另存一份。

    读不到才回退到 Windows 显示语言（老 tray_v2 的行为）——这样托盘里切、
    手机上切、看板里切，三个地方看到的是同一个值。
    """
    try:
        with open(os.path.join(DASH, "apps.json"), "r", encoding="utf-8") as f:
            raw = json.load(f).get("lang")
        if raw:
            return i18n.normalize_locale(raw)
    except Exception:
        pass
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "zh" if ((lid & 0xFF) == 0x04 or lid in (2052, 1028, 3076)) else "en"
    except Exception:
        return "zh"


def T(key):
    return i18n.ui_strings(tray_locale()).get(key, key)


def lang_label():
    return T("tray_lang_zh") if tray_locale() == "zh" else T("tray_lang_en")


def toggle_language(icon=None, item=None):
    """走服务端 /api/config 改 lang（不直接改文件——正在跑的服务看不到）。"""
    nxt = "en" if tray_locale() == "zh" else "zh"
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/config" % portcfg.read(),
            data=json.dumps({"lang": nxt}).encode("utf-8"), method="POST",
            headers={"X-Token": TOKEN, "Content-Type": "application/json"})
        with _OPENER.open(req, timeout=8) as r:
            ok = 200 <= r.status < 300
        log.info("托盘切换语言 -> %s ok=%s" % (nxt, ok))
        if icon is not None:
            icon.update_menu()
        return ok
    except Exception:
        log.error("托盘切换语言失败", exc_info=True)
        return False


def hosts():
    """USB 优先的主机地址列表"""
    try:
        sys.path.insert(0, DASH)
        import netinfo
        return netinfo.info()["order"]
    except Exception:
        log.warning("netinfo 失败", exc_info=True)
        return []


def best_host():
    hs = hosts()
    return hs[0] if hs else "127.0.0.1"


def dash_url():
    return "http://%s:%d/?k=%s" % (best_host(), portcfg.read(), TOKEN)


def kill_by_port(port=None):
    """把占着端口的进程干掉（只用于"重启服务"）"""
    if port is None:
        port = portcfg.read()
    try:
        import psutil
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == port and c.status == "LISTEN":
                p = psutil.Process(c.pid)
                p.terminate()
                try:
                    p.wait(3)
                except Exception:
                    p.kill()
                log.info("已结束占用 %d 的进程 pid=%s" % (port, c.pid))
                return True
    except Exception:
        log.warning("kill_by_port 失败", exc_info=True)
    return False


# ---------------------------------------------------------------- ZoomCam
# OBS Virtual Camera 是空壳设备，必须有 zoomcam.py 往里喂帧，Zoom/微信/Teams 才有画面。
# server.py 启动时会自动拉一次；这里再给一个手动重启，免得去找那两个 bat。

_ZOOM_CACHE = {"at": 0.0, "val": False}


def zoomcam_alive():
    """zoomcam 的单实例锁是个只 bind/listen、从不 accept 的端口。

    用 connect 去探会把它的 backlog 堵死（第二次探就直接超时），
    所以改成看"有没有进程在 38999 上 LISTEN"，再缓存 2 秒免得菜单频繁刷新时卡。
    """
    now = time.time()
    if now - _ZOOM_CACHE["at"] < 2.0:
        return _ZOOM_CACHE["val"]
    val = False
    try:
        import psutil
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == ZOOMCAM_LOCK and c.status == "LISTEN":
                val = True
                break
    except Exception:
        log.warning("探测 ZoomCam 失败", exc_info=True)
    _ZOOM_CACHE["at"], _ZOOM_CACHE["val"] = now, val
    return val


def zoomcam_restart(icon=None, item=None):
    try:
        kill_by_port(ZOOMCAM_LOCK)
        time.sleep(0.6)
        if not os.path.exists(ZOOMCAM_PY):
            msgbox("找不到 zoomcam.py：\n%s" % ZOOMCAM_PY)
            return
        args = [PYW, ZOOMCAM_PY]
        kw = dict(cwd=os.path.dirname(ZOOMCAM_PY),
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  close_fds=True)
        try:
            # 同样希望它脱离父作业：托盘退了 Zoom 摄像头也别断流
            subprocess.Popen(args, creationflags=NO_WINDOW | 0x01000000 | 0x00000008, **kw)
        except OSError:
            subprocess.Popen(args, creationflags=NO_WINDOW, **kw)
        log.info("已重启 ZoomCam")
    except Exception:
        log.error("重启 ZoomCam 失败", exc_info=True)


# ---------------------------------------------------------------- 开机自启

def autostart_cmd():
    return '"%s" "%s" --boot' % (os.path.normpath(PYW),
                                 os.path.normpath(os.path.join(DASH, "tray.py")))


def autostart_get():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v = winreg.QueryValueEx(k, RUN_NAME)[0]
        return "tray.py" in str(v).lower()
    except FileNotFoundError:
        return False
    except Exception:
        log.warning("读自启项失败", exc_info=True)
        return False


def autostart_set(on):
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_cmd())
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


# ---------------------------------------------------------------- 服务进程

class Server(object):
    def __init__(self):
        self.proc = None
        self.own = False
        self.fails = 0
        self.breakaway = True      # 父进程在受限作业里时 BREAKAWAY 会被拒，失败一次就记住

    def _spawn(self, flags):
        # v0.47F：pythonw + DEVNULL 会把 server 的 traceback 全吃掉，
        # 服务反复重启时完全无从查起。改成落盘 logs/server.err（追加）。
        errf = subprocess.DEVNULL
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            errf = open(os.path.join(LOG_DIR, "server.err"), "ab", buffering=0)
        except Exception:
            errf = subprocess.DEVNULL
        return subprocess.Popen(
            [PYW, SERVER], cwd=DASH,
            creationflags=flags,
            stdout=errf, stderr=errf,
            close_fds=True)

    def start(self):
        if port_alive():
            if not self.own:
                log.info("8865 已在监听，接管现有服务")
            return True
        # BREAKAWAY_FROM_JOB：让 server.py 脱离父进程的作业对象。
        # 否则托盘被强杀（任务管理器结束进程、控制台被关掉）时，
        # 子进程会跟着一起死 —— 这正是以前"托盘一没，看板全断"的原因。
        # 但如果托盘自己就在一个不允许 breakaway 的作业里（部分启动器/沙箱会这样），
        # CreateProcess 会直接拒绝访问，所以要退回普通方式，不能因此起不来。
        try:
            if self.breakaway:
                try:
                    self.proc = self._spawn(NO_WINDOW | 0x01000000)
                except OSError:
                    self.breakaway = False
                    log.warning("breakaway 被拒，改用普通方式启动 server.py")
                    self.proc = self._spawn(NO_WINDOW)
            else:
                self.proc = self._spawn(NO_WINDOW)
            self.own = True
            log.info("已启动 server.py pid=%d" % self.proc.pid)
            return True
        except Exception:
            log.error("启动 server.py 失败", exc_info=True)
            return False

    def alive(self):
        if self.own and self.proc is not None:
            return self.proc.poll() is None
        return port_alive()

    def stop(self):
        if self.own and self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        else:
            kill_by_port()

    def restart(self):
        log.info("重启服务")
        self.stop()
        time.sleep(1.2)
        self.fails = 0
        return self.start()

    def watchdog(self):
        """服务挂了自动拉起；连续失败就退避，避免疯狂重启"""
        while True:
            time.sleep(3)
            try:
                if self.alive():
                    self.fails = 0
                    continue
                log.warning("服务不在了，尝试重启（第 %d 次）" % (self.fails + 1))
                self.fails += 1
                if self.fails > 5:
                    time.sleep(30)
                    self.fails = 0
                self.start()
            except Exception:
                log.error("看门狗异常", exc_info=True)


# ---------------------------------------------------------------- 图标

def make_icon(color):
    """圆点图标。颜色就是状态，不用点开看。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=(22, 27, 34, 255))       # 深色底
    d.ellipse((12, 12, 52, 52), fill=color)                  # 状态色
    return img


COLORS = {
    "ok":   (63, 185, 80, 255),     # 绿：手机在推流
    "part": (210, 153, 34, 255),    # 黄：服务在，手机没连
    "off":  (248, 81, 73, 255),     # 红：服务没响应
}


def fetch_health():
    # /api/stats 只认 X-Token 请求头（?k= 只给 <img>/摄像头那类接口用），
    # 写成 ?k= 会一直 403 —— 托盘就会永远显示"服务没响应"。
    # 另外显式绕开系统代理：本机 127.0.0.1 走代理会被网关挡成 502。
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/stats" % portcfg.read(),
        headers={"X-Token": TOKEN})
    with _OPENER.open(req, timeout=3.0) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d.get("health") or {}


def evaluate(health):
    cam = health.get("cam") or {}
    mic = health.get("mic") or {}
    fps = float(cam.get("fps") or 0)
    if cam.get("on") and fps > 0.5:
        return "ok"
    return "part"


def describe(health):
    if not health:
        return "服务没响应"
    cam = health.get("cam") or {}
    mic = health.get("mic") or {}
    fps = float(cam.get("fps") or 0)
    parts = []
    parts.append("摄像头 " + ("正常 %.1ffps" % fps if cam.get("on") and fps > 0.5
                             else ("已连无画面" if cam.get("on") else "关闭")))
    parts.append("麦克风 " + ("启用" if mic.get("on") else "停用"))
    link = (cam.get("link") or "").lower()
    if link in ("usb", "wifi"):
        parts.append("USB" if link == "usb" else "WiFi")
    return " · ".join(parts)


# ---------------------------------------------------------------- 托盘

def ensure_shortcut():
    """首次运行在桌面放一个图标，之后就不再管"""
    try:
        import shortcut
        lnk = os.path.join(shortcut.desktop_path(), "AGENT 看板.lnk")
        if os.path.exists(lnk):
            return
        if not os.path.exists(PYW):
            log.warning("找不到 pythonw，跳过快捷方式: %s" % PYW)
            return
        ok = shortcut.create(lnk, PYW,
                             args='"%s"' % os.path.join(DASH, "tray.py"),
                             workdir=DASH, icon=ICO, desc="AGENT 看板")
        log.info("桌面快捷方式 %s -> %s" % ("已创建" if ok else "创建失败", lnk))
    except Exception:
        log.error("创建快捷方式失败", exc_info=True)


def first_run_tip():
    """第一次运行时告诉用户图标去哪了，之后不再打扰"""
    marker = os.path.join(LOG_DIR, ".tray_first_run")
    if os.path.exists(marker):
        return
    try:
        msgbox("AGENT 看板已经在后台运行了。\n\n"
               "图标在任务栏右下角的「^」折叠区里，\n"
               "可以把它拖到外面固定住，以后一眼就能看到。\n\n"
               "右键图标：打开看板 / 重启服务 / 放行防火墙 / 开机自启 / 退出。",
               "AGENT 看板 · 首次运行")
        open(marker, "w").close()
    except Exception:
        log.warning("首次提示失败", exc_info=True)


def ensure_ico():
    try:
        if os.path.exists(ICO):
            return
        make_icon(COLORS["ok"]).save(ICO, sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
        log.info("生成图标 %s" % ICO)
    except Exception:
        log.warning("生成 ico 失败", exc_info=True)


def main():
    log.info("========== 托盘启动 ==========")
    boot = "--boot" in sys.argv          # 开机自启时不弹浏览器

    # 单实例：第二次双击只打开看板，不再开第二个托盘
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
        lock.listen(1)
    except OSError:
        log.info("已有一个托盘在跑，直接打开看板")
        webbrowser.open(dash_url())
        return 0

    # v2 托盘（纯 Win32 版）在跑时，本版必须让位，否则两个托盘同时监督 server.py，
    # 会互相把对方起的服务判成"服务不在了"，来回重启。
    _v2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _v2.settimeout(0.4)
        _v2.connect(("127.0.0.1", LOCK_PORT + 1))       # 38995 = tray_v2 的锁
        log.info("检测到 tray_v2 在运行，本版不再启动")
        webbrowser.open(dash_url())
        return 0
    except Exception:
        pass
    finally:
        try:
            _v2.close()
        except Exception:
            pass

    try:
        import pystray
    except Exception:
        log.error("pystray 不可用", exc_info=True)
        msgbox("缺少 pystray，托盘无法启动。\n详情见 logs\\tray.log")
        return 1

    ensure_ico()
    ensure_shortcut()

    srv = Server()
    srv.start()
    threading.Thread(target=srv.watchdog, daemon=True).start()

    state = {"key": "off", "text": "启动中…"}

    def open_dash(icon=None, item=None):
        webbrowser.open(dash_url())

    def copy_url(icon=None, item=None):
        try:
            subprocess.run(["cmd", "/c", "clip"], input=dash_url().encode("utf-16le"),
                           creationflags=NO_WINDOW, check=False)
            log.info("已复制地址")
        except Exception:
            log.error("复制失败", exc_info=True)

    def do_restart(icon=None, item=None):
        srv.restart()

    def open_logs(icon=None, item=None):
        try:
            os.startfile(LOG_DIR)
        except Exception:
            log.error("打开日志目录失败", exc_info=True)

    def usb_tether(icon=None, item=None):
        """跳到手机「USB 网络共享」设置页（原来那个 开USB共享.bat）"""
        if not os.path.exists(ADB):
            msgbox("找不到 adb：\n%s" % ADB)
            return
        try:
            r = subprocess.run(
                [ADB, "shell", "am", "start", "-a", "android.settings.TETHER_SETTINGS"],
                capture_output=True, timeout=8, creationflags=NO_WINDOW)
            out = (r.stdout + r.stderr).decode("utf-8", "ignore").strip()
            log.info("打开USB共享页 rc=%s adb端口=%s %s" % (r.returncode, adb_port.PORT, out[:120]))
            if r.returncode != 0 or "Error" in out or "error" in out:
                msgbox("手机上没打开。请确认：\n"
                       "1) 数据线已插\n2) 手机上点了「允许USB调试」\n\n%s" % out[:200])
        except Exception as e:
            log.error("打开USB共享页失败", exc_info=True)
            msgbox("打开失败：%s" % e)

    def audio_fix(icon=None, item=None):
        """把三个默认录音设备都设回 CABLE Output。

        插过 USB 麦克风 / 蓝牙耳机后，Windows 会把默认录音设备抢走，
        电脑端就"听不到手机"了。原来要点一个 bat，现在收进菜单。
        """
        if not os.path.exists(AUDIO_ROUTE):
            msgbox("找不到 audio_route.py：\n%s" % AUDIO_ROUTE)
            return
        try:
            r = subprocess.run([PYW, AUDIO_ROUTE, "set", "CABLE"],
                               capture_output=True, timeout=20,
                               creationflags=NO_WINDOW)
            out = (r.stdout or b"").decode("utf-8", "ignore").strip()
            log.info("重设默认录音设备 rc=%s\n%s" % (r.returncode, out))
            msgbox("默认录音设备已重设为 CABLE Output。\n\n"
                   "如果某个软件还是认不到，重启那个软件即可。\n\n" + out[-400:])
        except Exception as e:
            log.error("重设默认录音设备失败", exc_info=True)
            msgbox("重设失败：%s" % e)

    def firewall_fix(icon=None, item=None):
        """换网络/换电脑后手机连不上时点一次（需要管理员）"""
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
            log.info("防火墙放行 ShellExecute rc=%s" % rc)
            if rc <= 32:
                msgbox("需要管理员权限，操作被取消了。\n换网络后手机连不上时再点一次。")
        except Exception:
            log.error("防火墙放行失败", exc_info=True)

    def make_shortcut(icon=None, item=None):
        try:
            import shortcut
            lnk = os.path.join(shortcut.desktop_path(), "AGENT 看板.lnk")
            ok = shortcut.create(lnk, PYW,
                                 args='"%s"' % os.path.join(DASH, "tray.py"),
                                 workdir=DASH, icon=ICO, desc="AGENT 看板")
            msgbox("桌面快捷方式已创建。\n%s" % lnk if ok else "创建失败，详情见 logs\\tray.log")
        except Exception:
            log.error("创建快捷方式失败", exc_info=True)

    def toggle_auto(icon=None, item=None):
        autostart_set(not autostart_get())

    def do_quit(icon, item):
        log.info("用户退出")
        srv.stop()
        icon.stop()

    def status_text(item=None):
        return state["text"]

    menu = pystray.Menu(
        pystray.MenuItem(lambda i: state["text"], None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: T("desk_m1"), open_dash, default=True),
        pystray.MenuItem(lambda i: T("desk_m4"), copy_url),
        pystray.MenuItem(lambda i: T("desk_m5"), usb_tether),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: T("desk_m6"), do_restart),
        pystray.MenuItem(lambda i: T("tray_zoom_on") if zoomcam_alive()
                         else T("tray_zoom_off"), zoomcam_restart),
        pystray.MenuItem(lambda i: T("desk_m8"), open_logs),
        pystray.MenuItem(lambda i: T("desk_m9"), audio_fix),
        pystray.MenuItem(lambda i: T("desk_m10"), firewall_fix),
        pystray.MenuItem(lambda i: T("tray_shortcut"), make_shortcut),
        pystray.MenuItem(lambda i: T("desk_m11"), toggle_auto,
                         checked=lambda i: autostart_get()),
        pystray.MenuItem(lambda i: lang_label(), toggle_language),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: T("desk_m12"), do_quit),
    )

    icon = pystray.Icon("agentdash", make_icon(COLORS["off"]), "AGENT 看板", menu)

    def poll():
        miss = 0
        while True:
            try:
                h = fetch_health()
                miss = 0
                key = evaluate(h)
                text = describe(h)
            except Exception:
                # /api/stats 每次都要现读音量设备，偶尔会超过 3 秒。
                # 一次超时就把图标点红会一直闪，所以连错 2 次才判死。
                miss += 1
                h, key, text = {}, state["key"], state["text"]
                if miss >= 2:
                    key, text = "off", "服务没响应"
            if key != state["key"]:
                log.info("状态 %s -> %s | %s" % (state["key"], key, text))
            state["key"], state["text"] = key, text
            try:
                icon.icon = make_icon(COLORS[key])
                icon.title = "AGENT 看板\n" + text
            except Exception:
                log.warning("更新图标失败", exc_info=True)
            time.sleep(3)

    def setup(ic):
        log.info("托盘已就绪")
        threading.Thread(target=poll, daemon=True).start()
        # Win10 管不了图标放哪，新图标默认进折叠区（任务栏那个 ^），
        # 所以主动弹一条通知，否则用户以为没启动 —— 这就是以前"托盘闪退"的观感来源。
        try:
            ic.notify("已在后台运行。右键这个图标可以打开看板、重启服务、设置开机自启。",
                      "AGENT 看板")
        except Exception:
            log.warning("通知失败", exc_info=True)
        if not boot:
            open_dash()
            first_run_tip()

    try:
        icon.run(setup=setup)          # 必须主线程，pystray win32 的硬性要求
    except Exception:
        log.error("托盘主循环异常", exc_info=True)
    finally:
        log.info("========== 托盘退出 ==========")
    return 0


if __name__ == "__main__":
    sys.exit(main())
