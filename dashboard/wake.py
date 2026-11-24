# -*- coding: utf-8 -*-
"""v1.05：手机省电待机后，由电脑端负责"开机/休眠恢复时主动唤起重连"。

背景：手机端 CamService 断线 10 分钟会关相机进深度待机（省电大头），MicService
断线放锁待机。待机期间手机只做 3 分钟一次的兜底自检，主力唤醒交给电脑端 adb。

本模块做两件事：
  1. record()：每 5 秒把"此刻 cam / mic 是否真的在推"写进 logs/device_intent.json。
     电脑正常关机前最后一次写入 = 用户昨晚的真实意图。
  2. wake_once()：电脑启动 / 服务起来时读意图文件，只在"昨晚确实在推"时
     用 adb 带 host 唤起对应服务。手机端收到后立刻退待机、重开相机 / 重连。

隐私红线（用户明确要求）：
  · 摄像头默认关闭。意图文件缺失 / cam=false / 读不出来 → 一律不唤起摄像头。
  · 只有"关机前 cam_bridge 确实在收帧"才会被记录为 cam=true，才自动恢复。
  · mic 沿用 mic_auto 开关：关掉后即使意图=true 也不拉起（不破坏"关麦克风能真关"）。

USB 常插场景：唤起走 adb am start-foreground-service（秒级，不依赖手机自检周期）。
所有 adb 调用继承 adb_port 设好的 15037 + 物理机序列号。
"""
import os
import sys
import json
import time
import subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJ = os.path.dirname(_HERE)
ADB = os.path.join(_PROJ, "platform-tools", "adb.exe")
INTENT_PATH = os.path.join(_PROJ, "logs", "device_intent.json")
_NO_WIN = 0x08000000          # CREATE_NO_WINDOW，pythonw 下不弹黑窗

# import 时就让 adb_port 写好端口 / 序列号环境变量（和 mic_bridge/watchdog 同款）
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import adb_port                # noqa: E402  F401 —— 副作用：os.environ

_CAM_SVC = "com.zombieold.agentdash/.CamService"
_MIC_SVC = "com.zombieold.agentdash/.MicService"


def _adb(args, timeout=8):
    if not os.path.exists(ADB):
        return ""
    try:
        r = subprocess.run([ADB] + list(args), capture_output=True,
                           timeout=timeout, creationflags=_NO_WIN)
        return ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "ignore")
    except Exception:
        return ""


def phone_present():
    return "\tdevice" in _adb(["devices"])


def usb_host():
    try:
        import netinfo
        return netinfo.info().get("usb") or ""
    except Exception:
        return ""


def record(cam_on, mic_on):
    """每 5 秒由 server 主循环调用：把当前真实推流状态原子写进意图文件。

    关机前最后一次调用的值即"昨晚意图"。cam_on 来自 cam_bridge.status()['on']
    （有帧进来才是 True），mic_on 来自 mic_bridge.status()['on']。
    """
    data = {"cam": bool(cam_on), "mic": bool(mic_on), "ts": int(time.time())}
    tmp = INTENT_PATH + ".tmp"
    try:
        os.makedirs(os.path.dirname(INTENT_PATH), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, INTENT_PATH)
    except Exception:
        pass
    return data


def load():
    try:
        with open(INTENT_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return {"cam": bool(d.get("cam")), "mic": bool(d.get("mic")),
                "ts": int(d.get("ts") or 0)}
    except Exception:
        return {"cam": False, "mic": False, "ts": 0}


def _push(svc, action, host):
    """adb 带 host 拉起手机服务；手机 onStartCommand 退待机立刻重连。"""
    out = _adb(["shell", "am", "start-foreground-service", "-n", svc,
                "-a", action, "--es", "host", host])
    return "Error" not in out and "error" not in out.lower()


def wake_once(mic_auto=True, force_cam=False):
    """开机时调一次：按昨晚意图唤起手机服务。返回本次唤起了哪些。

    force_cam=False（默认）：只在意图 cam=true 时才唤起摄像头 —— 隐私红线。
    force_cam=True：仅供"用户昨晚明确开着、且这次是他本人确认"的调试场景，产品不调用。
    """
    woke = {"cam": False, "mic": False}
    if not phone_present():
        return woke
    host = usb_host()
    if not host:
        return woke
    intent = load()
    # 摄像头：默认关，只有昨晚确实在推才恢复（且必须拿到 host）
    if (force_cam or intent["cam"]) and _push(_CAM_SVC, "cam.start", host):
        woke["cam"] = True
    # 麦克风：意图 on 且 mic_auto 开着才唤起（尊重用户的"关麦克风"设置）
    if intent["mic"] and mic_auto and _push(_MIC_SVC, "mic.start", host):
        woke["mic"] = True
    return woke


def intent_loop(cam_status_fn, mic_status_fn, interval=5):
    """常驻线程：每 interval 秒记录一次真实推流状态，作为下次开机的意图。"""
    while True:
        try:
            record(cam_status_fn(), mic_status_fn())
        except Exception:
            pass
        time.sleep(interval)
