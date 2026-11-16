# -*- coding: utf-8 -*-
"""v0.27：PC 端自动把手机 APK 装到 USB 连着的手机上。

用户电脑上原本可能什么都没有：没有 adb、没有 Python、没有 Android SDK。
所以这里只用本分发包自带的 platform-tools/adb.exe，绝不依赖系统 PATH，
也不要求用户预装任何开发环境。整套东西解压出来就是全的。

策略：
  · 每 30 秒巡检一次 adb devices，只在设备状态为 device 时动手。
  · 以 (设备序列号, APK 文件大小+修改时间) 为幂等键：同一个 APK 只装一次，
    换了新版 APK（重打包）才会重新覆盖安装，避免每次服务重启都把手机 APP 杀掉。
  · unauthorized 时写状态供托盘提示「请在手机上允许 USB 调试」。
  · 状态写 logs/autoinstall.json，托盘在另一个进程里读它，不共享内存。
"""
import json
import os
import subprocess
import sys
import threading
import time

# v0.39：adb 控制端口统一 15037（import 时写 os.environ，subprocess 继承）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adb_port                                  # noqa: E402

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADB = os.path.join(PROJ, "platform-tools", "adb.exe")
PKG = "com.zombieold.agentdash"
STATE_PATH = os.path.join(PROJ, "logs", "autoinstall.json")
DONE_PATH = os.path.join(PROJ, "logs", "autoinstall_done.json")
NO_WIN = 0x08000000          # CREATE_NO_WINDOW，pythonw 下不弹黑窗

# 分发包把 APK 放在根目录；自用版在 apk/dist/。两个都认。
APK_CANDIDATES = [
    os.path.join(PROJ, "AgentDash.apk"),
    os.path.join(PROJ, "apk", "dist", "agent-dash.apk"),
]

_LOCK = threading.Lock()
_state = "starting"
_serial = ""


def _load_done():
    """v0.27：已装过的 (设备, APK签名) 落盘。
    server.py 每次重启都会新建进程，如果只放内存，用户每重启一次服务、
    手机上的 APP 就被 adb install -r 杀掉一次，看板会莫名其妙断掉。"""
    try:
        with open(DONE_PATH, encoding="utf-8") as f:
            return set(tuple(x) for x in json.load(f))
    except Exception:
        return set()


def _save_done():
    try:
        os.makedirs(os.path.dirname(DONE_PATH), exist_ok=True)
        with open(DONE_PATH, "w", encoding="utf-8") as f:
            json.dump(sorted(list(_installed)), f)
    except Exception:
        pass


_installed = _load_done()


def apk_path():
    for p in APK_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


def _run(args, timeout=20):
    if not os.path.isfile(ADB):
        return None
    try:
        p = subprocess.run([ADB] + args, capture_output=True, timeout=timeout,
                           creationflags=NO_WIN, encoding="utf-8", errors="replace")
        return (p.stdout or "") + (p.stderr or "")
    except Exception:
        return None


def _devices():
    out = _run(["devices"], 10)
    if out is None:
        return []
    res = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and not line.startswith("*"):
            res.append((parts[0], parts[1]))
    return res


def _write_state(state, serial="", detail=""):
    global _state, _serial
    with _LOCK:
        _state, _serial = state, serial
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            tmp = STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"state": state, "serial": serial, "detail": detail[:300],
                           "ts": int(time.time())}, f, ensure_ascii=False)
            os.replace(tmp, STATE_PATH)
        except Exception:
            pass


def status():
    with _LOCK:
        return {"state": _state, "serial": _serial}


def _apk_sig(path):
    """v0.44：用内容 hash 判 APK 版本，别只看 size-mtime。

    重编译前后大小可能一模一样（v0.43 → v0.44 实测都是 49638 字节），
    有些解压工具还会把 mtime 抹成同一个值，两种情况下 -r 覆盖安装都会被
    「已装过」跳过，手机上留着旧 APK。内容 hash 保证每次真改了就重装。
    """
    try:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return "sha256-" + h.hexdigest()[:16]
    except Exception:
        return "%d-%d" % (os.path.getsize(path), int(os.path.getmtime(path)))


def once():
    """跑一轮。返回状态字符串，供日志与托盘使用。"""
    apk = apk_path()
    if not apk or not os.path.isfile(ADB):
        _write_state("missing")
        return "missing"

    devices = _devices()
    if not devices:
        _write_state("no_device")
        return "no_device"

    unauthorized = False
    sig = _apk_sig(apk)
    result = "no_device"

    for serial, st in devices:
        if st == "unauthorized":
            unauthorized = True
            continue
        if st != "device":
            continue
        key = (serial, sig)
        if key in _installed:
            result = "installed"
            _write_state("installed", serial)   # 重启后也要让托盘显示「已安装」
            continue
        # -r 覆盖安装：已装旧版也能升上来；装失败不记成功，下一轮会再试
        out = _run(["-s", serial, "install", "-r", apk], 90)
        if out is not None and "Success" in out:
            _installed.add(key)
            _save_done()
            result = "installed"
            _write_state("installed", serial)
        else:
            result = "failed"
            _write_state("failed", serial,
                         detail=(out if out is not None else "<adb no output>").strip())

    if unauthorized and result != "installed":
        _write_state("unauthorized")
        return "unauthorized"
    if result == "no_device":
        _write_state("no_device")
    return result


def loop():
    # 开机后 rndis / adb 设备可能要几分钟才在线，所以是常驻低频巡检而不是只跑一次。
    while True:
        try:
            once()
        except Exception:
            _write_state("failed")
        time.sleep(30)
