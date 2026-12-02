#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.13：更多硬件数据采集 —— 温度 / 风扇 / 刷新率 / 链路 ping / CPU 频率 / 电池。

设计原则（用户铁律：不造假、读不到就明说）：
  * 只返回**真实读到**的数值；读不到的传感器给 None + 原因，前端显示「--」，
    测试记录里写清本机哪些读到、哪些读不到。绝不编造温度/风扇数字。
  * 不装第三方传感器库（LibreHardwareMonitor 等）—— 不改用户机器环境。
    Windows 上 CPU/主板温度靠 WMI 的 Win32_TemperatureProbe /
    MSAcpi_ThermalZoneTemperature，绝大多数消费级机器返回占位符或需要管理员权限，
    本机实测读不到；GPU 温度走 nvidia-smi（已有 N 卡时可靠）。
  * 全程不启 wmic（安全策略拦），刷新率用 ctypes 调 user32.EnumDisplaySettingsW。
  * 带缓存：WMI / nvidia-smi / ping 都是慢调用，不能让 1.5s 的 STATE 主循环卡住。
    collect() 返回缓存快照；后台 watcher 每 5s 刷一次。
"""
import os
import re
import time
import subprocess

import psutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADB = os.path.join(ROOT, "platform-tools", "adb.exe")
_NO_WIN = 0x08000000
REFRESH_SEC = 5

_lock = __import__("threading").Lock()
_cache = {
    "ts": 0,
    "gpu_temp": None,        # °C，nvidia-smi
    "cpu_temp": None,        # °C，WMI（本机读不到）
    "fan_rpm": None,         # RPM，WMI（本机读不到）
    "cpu_freq_mhz": None,
    "battery_pct": None,
    "battery_plugged": None,
    "refresh_hz": None,      # 屏幕刷新率
    "screen": "",            # 分辨率字符串
    "ping_ms": None,         # 到手机的链路 RTT
    "ping_host": "",
    "notes": {},             # 每个传感器读不到的原因
}
_started = False


def _run(argv, t=6):
    try:
        r = subprocess.run(argv, capture_output=True, timeout=t,
                           creationflags=_NO_WIN)
        return r.returncode, r.stdout.decode("utf-8", "ignore")
    except Exception as e:
        return -1, ""


def _num(v):
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def _gpu_temp():
    """nvidia-smi 读 GPU 温度；无 N 卡 / 命令失败 → None。"""
    rc, out = _run(["nvidia-smi", "--query-gpu=temperature.gpu",
                    "--format=csv,noheader,nounits"], 6)
    if rc != 0 or not out.strip():
        return None, "nvidia-smi 不可用或无 NVIDIA 显卡"
    v = _num(out.strip().splitlines()[0].strip())
    return v, None if v is not None else "nvidia-smi 返回非数值"


def _cpu_temp_fan():
    """WMI 读 CPU 温度 / 风扇转速。消费级机器普遍读不到，如实返回原因。"""
    temp = fan = None
    notes = {}
    # Win32_TemperatureProbe：不少机器返回占位符 '数字传感器X' / 空 CurrentReading
    rc, out = _run([
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                     "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
        "-NoProfile", "-NonInteractive", "-Command",
        "$t=Get-CimInstance Win32_TemperatureProbe -EA SilentlyContinue;"
        "foreach($x in $t){if($x.CurrentReading -is [int]){Write-Output $x.CurrentReading}};"
        "$f=Get-CimInstance Win32_Fan -EA SilentlyContinue;"
        "foreach($y in $f){if($y.DesiredSpeed -is [int] -and $y.DesiredSpeed -gt 0){"
        "Write-Output ('FAN:'+$y.DesiredSpeed)}}"
    ], 8)
    if rc == 0 and out:
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("FAN:"):
                fan = fan or _num(line[4:])
            elif temp is None:
                temp = _num(line)
    if temp is None:
        notes["cpu_temp"] = "WMI Win32_TemperatureProbe 无有效读数（本机返回占位符）"
    if fan is None:
        notes["fan_rpm"] = "WMI Win32_Fan 无有效读数（本机不支持）"
    return temp, fan, notes


def _refresh():
    """ctypes 调 user32.EnumDisplaySettingsW 读主屏刷新率 + 分辨率。"""
    try:
        import ctypes
        from ctypes import wintypes

        class DEVMODE(ctypes.Structure):
            _fields_ = [("dmDeviceName", wintypes.WCHAR * 32),
                        ("dmSpecVersion", wintypes.WORD),
                        ("dmDriverVersion", wintypes.WORD),
                        ("dmSize", wintypes.WORD),
                        ("dmDriverExtra", wintypes.WORD),
                        ("dmFields", wintypes.DWORD),
                        ("dmOrientation", ctypes.c_short),
                        ("dmPaperSize", ctypes.c_short),
                        ("dmPaperLength", ctypes.c_short),
                        ("dmPaperWidth", ctypes.c_short),
                        ("dmScale", ctypes.c_short),
                        ("dmCopies", ctypes.c_short),
                        ("dmDefaultSource", ctypes.c_short),
                        ("dmPrintQuality", ctypes.c_short),
                        ("dmColor", ctypes.c_short),
                        ("dmDuplex", ctypes.c_short),
                        ("dmYResolution", ctypes.c_short),
                        ("dmTTOption", ctypes.c_short),
                        ("dmCollate", ctypes.c_short),
                        ("dmFormName", wintypes.WCHAR * 32),
                        ("dmLogPixels", wintypes.WORD),
                        ("dmBitsPerPel", wintypes.DWORD),
                        ("dmPelsWidth", wintypes.DWORD),
                        ("dmPelsHeight", wintypes.DWORD),
                        ("dmDisplayFlags", wintypes.DWORD),
                        ("dmDisplayFrequency", wintypes.DWORD),
                        ("dmICMMethod", wintypes.DWORD),
                        ("dmICMIntent", wintypes.DWORD),
                        ("dmMediaType", wintypes.DWORD),
                        ("dmDitherType", wintypes.DWORD),
                        ("dmReserved1", wintypes.DWORD),
                        ("dmReserved2", wintypes.DWORD),
                        ("dmPanningWidth", wintypes.DWORD),
                        ("dmPanningHeight", wintypes.DWORD)]

        dm = DEVMODE()
        dm.dmSize = ctypes.sizeof(DEVMODE)
        ok = ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
        if not ok:
            return None, "", "EnumDisplaySettingsW 失败"
        hz = _num(dm.dmDisplayFrequency)
        screen = "%dx%d" % (dm.dmPelsWidth, dm.dmPelsHeight)
        return hz, screen, None
    except Exception as e:
        return None, "", "刷新率读取失败：%s" % e


def _phone_host():
    """手机 IP 从正在推流的 mic 客户端取（最准）：先 mic_bridge 的状态，
    再退到 wake 意图文件。netinfo.hosts_csv() 是给手机连的**本机** IP，不是手机。"""
    try:
        import mic_bridge
        st = mic_bridge.status() if hasattr(mic_bridge, "status") else None
        ip = (st or {}).get("client") if isinstance(st, dict) else None
        if ip and re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", ip):
            return ip
    except Exception:
        pass
    try:
        import json
        p = os.path.join(ROOT, "logs", "device_intent.json")
        with open(p, encoding="utf-8") as f:
            d = json.load(f) or {}
        ip = d.get("host") or d.get("client")
        if ip and re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", str(ip)):
            return str(ip)
    except Exception:
        pass
    return ""


def _ping(host):
    if not host:
        return None, "没有可 ping 的手机地址"
    rc, out = _run(["ping", "-n", "1", "-w", "1000", host], 3)
    if rc != 0:
        return None, "ping %s 超时" % host
    m = re.search(r"(?:time|ʱ)[=<]\s*(\d+)\s*ms", out)
    if not m:
        m = re.search(r"(\d+)\s*ms", out)
    return (_num(m.group(1)) if m else None), None


def refresh():
    """真正采集一次（慢），更新缓存。任何子系统失败都不抛、只记原因。"""
    notes = {}
    global _cache
    gpu, why = _gpu_temp()
    if why:
        notes["gpu_temp"] = why
    cpu_t, fan, wn = _cpu_temp_fan()
    notes.update(wn)
    hz, screen, why = _refresh()
    if why:
        notes["refresh_hz"] = why
    try:
        freq = psutil.cpu_freq()
        cpu_freq = _num(freq.current) if freq else None
    except Exception:
        cpu_freq = None
    try:
        bat = psutil.sensors_battery()
        bpct = _num(bat.percent) if bat else None
        bplug = bool(bat.power_plugged) if bat else None
    except Exception:
        bpct = bplug = None
    host = _phone_host()
    ping, why = _ping(host)
    if why:
        notes["ping_ms"] = why
    with _lock:
        _cache.update({
            "ts": int(time.time()),
            "gpu_temp": gpu, "cpu_temp": cpu_t, "fan_rpm": fan,
            "cpu_freq_mhz": cpu_freq,
            "battery_pct": bpct, "battery_plugged": bplug,
            "refresh_hz": hz, "screen": screen,
            "ping_ms": ping, "ping_host": host,
            "notes": notes,
        })


def collect():
    """给 /api/stats 用的只读快照（不触发采集）。"""
    with _lock:
        out = dict(_cache)
    out["notes"] = dict(out.get("notes") or {})
    return out


def _loop():
    while True:
        try:
            refresh()
        except Exception:
            pass
        time.sleep(REFRESH_SEC)


def start_watcher():
    global _started
    if _started:
        return
    _started = True
    # 同步先采一次：避免服务刚启动、后台线程还没跑完时 /api/stats 返回空 hw，
    # 手机首屏会闪一片 "--"。之后交给后台线程每 5s 刷新。
    try:
        refresh()
    except Exception:
        pass
    import threading
    threading.Thread(target=_loop, name="hwdata", daemon=True).start()
