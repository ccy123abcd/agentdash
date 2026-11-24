# -*- coding: utf-8 -*-
"""v1.08：匿名诊断回传（opt-in）。

设计原则（写进 EULA，用户可随时关）：
  · 默认关闭 —— 只有用户在设置页主动打开才收集/发送。
  · 只收排障必需的脱敏字段：版本号、OS、异常类型与摘要、链路类型、
    手机型号（只留品牌+型号，去掉序列号）。
  · 绝不收：token / 激活码 / 设备指纹 fp / IP / 摄像头画面 / 录音 / 文件路径 /
    联系人 / 剪贴板 —— 这些在 _redact() 里被明确剔除。
  · 端点可配置（diag_endpoint），留空则只写本地日志、不外发。
  · 任何失败都静默，绝不影响看板/麦克风/摄像头主流程。

纯标准库，零第三方依赖，和 updater.py 同一风格。
"""
import os
import json
import time
import threading
import traceback
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
LOG_DIR = os.path.join(PROJ, "logs")
LOCAL_LOG = os.path.join(LOG_DIR, "diagnostics.log")
CONFIG_PATH = os.path.join(HERE, "apps.json")

MAX_EVENTS = 50                 # 环形缓冲，最多留 50 条摘要
_lock = threading.Lock()
_events = []


def _version():
    """版本从仓库根的 VERSION / git tag 读，失败写 unknown。"""
    try:
        p = os.path.join(PROJ, "VERSION")
        if os.path.exists(p):
            v = open(p, encoding="utf-8").read().strip().lstrip("v")
            if v:
                return v
    except Exception:
        pass
    return "unknown"


def _config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def enabled():
    return bool(_config().get("diag_enabled", False))


def endpoint():
    ep = _config().get("diag_endpoint", "")
    return ep.strip() if isinstance(ep, str) else ""


def _redact(text):
    """把敏感串从摘要里抹掉——宁可少报，不可泄露。"""
    if not text:
        return ""
    s = str(text)
    cfg = _config()
    secrets = [cfg.get("token", ""), cfg.get("license_code", ""),
               cfg.get("device_fp", "")]
    for sec in secrets:
        if sec and len(str(sec)) >= 4:
            s = s.replace(str(sec), "[redacted]")
    # 常见敏感形态：绝对路径（正反斜杠都要）、盘符、用户目录、邮箱、IP、token= 参数
    import re
    s = re.sub(r"[A-Za-z]:[\\/][^\s\"']*", "[path]", s)   # C:\foo / C:/foo（含盘符）
    s = re.sub(r"(?i)(?:users|home|用户)[\\/][^\s\"']+", "[path]", s)
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", s)
    s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "[ip]", s)
    s = re.sub(r"(?i)(token|code|key|fp)=[^\s&]+", r"\1=[redacted]", s)
    return s[:500]


def note(kind, detail=""):
    """记一条脱敏摘要到本地环形缓冲。主流程里调用，永不抛异常。"""
    try:
        rec = {"t": int(time.time()), "kind": _redact(kind),
               "detail": _redact(detail)}
        with _lock:
            _events.append(rec)
            if len(_events) > MAX_EVENTS:
                del _events[:len(_events) - MAX_EVENTS]
    except Exception:
        pass


def note_exception(kind, exc):
    try:
        note(kind, "%s: %s" % (type(exc).__name__, exc))
    except Exception:
        pass


def collect():
    """生成一份匿名报告（脱敏后）。不含任何隐私字段。"""
    try:
        import platform
        env = {
            "os": platform.system(),
            "os_ver": platform.version(),
            "arch": platform.machine(),
        }
    except Exception:
        env = {}
    with _lock:
        events = list(_events)
    return {
        "schema": 1,
        "app": "AgentDash",
        "version": _version(),
        "env": env,
        "link": _link_type(),
        "events": events,
        "ts": int(time.time()),
    }


def _link_type():
    """只报链路大类，不报任何 IP。"""
    try:
        import netinfo
        order = netinfo.order()
        return order[0] if order else "unknown"
    except Exception:
        return "unknown"


def _local_write(report):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOCAL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(report, ensure_ascii=False) + "\n")
    except Exception:
        pass


def send(reason="manual"):
    """opt-in 时把当前报告发到端点；成功/失败都返回可展示的结果 dict。"""
    report = collect()
    report["reason"] = reason
    _local_write(report)
    if not enabled():
        return {"ok": False, "sent": False, "reason": "disabled",
                "msg": "匿名诊断未开启"}
    ep = endpoint()
    if not ep:
        return {"ok": False, "sent": False, "reason": "no_endpoint",
                "msg": "未配置回传端点，已存本地日志"}
    try:
        body = json.dumps(report, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            ep, data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "User-Agent": "AgentDash-Diag/1.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            code = r.status
        return {"ok": 200 <= code < 300, "sent": True, "status": code,
                "msg": "已发送" if code < 300 else "服务端返回 %d" % code}
    except Exception as e:
        # 绝不把异常细节回吐给 UI（可能含端点/路径），只给通用文案
        return {"ok": False, "sent": False, "reason": "send_failed",
                "msg": "发送失败，已存本地日志"}


def _watch_loop(interval=60):
    """后台扫现有日志里的 ERROR/Traceback 摘要，避免侵入现有 except。
    只在 opt-in 开启时抓；默认关时连读都不读，零开销。"""
    seen = set()
    watched = ["tray-v2.log", "watchdog.log", "run.log"]
    import re
    pat = re.compile(r"(?i)(error|traceback|exception|failed|失败|错误)")
    while True:
        try:
            if enabled():
                for name in watched:
                    p = os.path.join(LOG_DIR, name)
                    if not os.path.exists(p):
                        continue
                    try:
                        with open(p, "r", encoding="utf-8", errors="replace") as f:
                            lines = f.readlines()[-300:]
                    except Exception:
                        continue
                    for ln in lines:
                        if pat.search(ln):
                            key = (name, ln.strip()[:160])
                            if key not in seen:
                                seen.add(key)
                                note("log.%s" % name, ln.strip())
                                if len(seen) > 200:
                                    seen.clear()
        except Exception:
            pass
        time.sleep(interval)


def start_watcher():
    threading.Thread(target=_watch_loop, name="diag-watcher", daemon=True).start()


def clear():
    with _lock:
        del _events[:]


def preview():
    """给设置页预览：当前会收集哪些字段（不含实际值，防止误显示隐私）。"""
    return {
        "fields": ["version", "os", "os_ver", "arch", "link", "events(kind,detail)"],
        "excluded": ["token", "license_code", "device_fp", "ip",
                     "camera_frame", "audio", "file_path"],
        "event_count": len(_events),
        "enabled": enabled(),
        "endpoint_configured": bool(endpoint()),
    }
