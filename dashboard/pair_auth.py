# -*- coding: utf-8 -*-
"""v1.61：配对窗口 + PC 弹窗确认 + 鉴权失败限速。

背景（Morty 2026-12-10 审计的高危洞）：
  GET /api/pair  对任何局域网来源直接发 token（/setup 同样），
  拿到 token 后 POST /api/config 写 apps → POST /api/launch 执行 os.startfile，
  同一 WiFi 下任何设备三步即可在用户电脑上任意启动程序。
  cam/mic 桥（8868/8869）也无鉴权，谁都能推假画面/假音频。

本模块只管「鉴权层」，不碰推流、看板、计费。三个职责：
  1. 配对窗口：默认关闭；托盘点「允许新设备配对」开 2 分钟，窗口外一律不发 token。
  2. PC 确认：窗口内请求 token 时生成待确认项，PC 弹窗显示请求设备 IP，
     用户点同意才发、拒绝/超时不发。已配对设备（手上已有正确 token）不受窗口管辖。
  3. 失败限速：鉴权失败按来源 IP 计数，连续失败 N 次锁 M 分钟。

设计约束：
  - 纯逻辑不依赖 server 的 handler，便于静态闸门测试；
  - 状态在进程内（重启即清空窗口/待确认/失败计数，Token 本身仍持久化），
    不新增磁盘文件、不进分发包敏感数据；
  - 「已配对」的判定用请求自带的 token 校验（X-Token / ?k=），不靠 IP 白名单
    （IP 会变、会漂移，白名单反而漏）。
"""
import threading
import time

WINDOW_SECONDS = 120          # 配对窗口 2 分钟
CONFIRM_TTL = 120             # 待确认请求有效期，与窗口一致
FAIL_LIMIT = 10               # 同 IP 连续失败 N 次
LOCK_SECONDS = 300            # 锁 5 分钟

_LOCK = threading.RLock()
_WINDOW_UNTIL = [0.0]          # 配对窗口截止时间戳（0 = 关闭）
_PENDING = {}                 # nonce -> {ip, ts}
# v1.63：已批准待消费的请求。PC 点「是」时把 pending 移到这里（而不是删掉），
# 手机下一次轮询 take_approved() 才真正拿走 —— 一次性、带过期、校验来源 IP。
# 原来 confirm() 直接 pop 掉 pending，轮询再 confirm 必然空 → 永远 403 pair_pending。
_APPROVED = {}                # nonce -> {ip, ts}
_FAILS = {}                   # ip -> [失败次数, 锁截止时间戳]
_EVENTS = []                  # 最近的鉴权事件，给托盘/设置页显示（最多 30 条）


def now():
    return time.time()


def _event(kind, ip, detail=""):
    _EVENTS.append({"kind": kind, "ip": ip, "detail": detail, "ts": now()})
    if len(_EVENTS) > 30:
        del _EVENTS[:len(_EVENTS) - 30]


# ---- 配对窗口 ---------------------------------------------------------------
def open_window(seconds=WINDOW_SECONDS):
    """托盘点「允许新设备配对」调用。返回截止时间戳。"""
    with _LOCK:
        _WINDOW_UNTIL[0] = now() + max(1, int(seconds))
        _PENDING.clear()
        _APPROVED.clear()
        _event("window_open", "", str(int(_WINDOW_UNTIL[0])))
        return _WINDOW_UNTIL[0]


def close_window():
    with _LOCK:
        _WINDOW_UNTIL[0] = 0.0
        _PENDING.clear()
        _APPROVED.clear()
        _event("window_close", "", "")


def window_remaining():
    """返回窗口剩余秒数（0 = 已关闭/过期）。"""
    with _LOCK:
        return max(0, int(_WINDOW_UNTIL[0] - now()))


def window_open():
    return window_remaining() > 0


# ---- 待确认请求 -------------------------------------------------------------
def create_request(ip, nonce):
    """窗口内来请求 token 时调用。返回 True 表示已生成待确认项。"""
    with _LOCK:
        if _WINDOW_UNTIL[0] <= now():
            return False
        _PENDING[str(nonce)] = {"ip": str(ip), "ts": now()}
        _event("pair_request", str(ip), str(nonce))
        return True


def pending_list():
    """给 PC 弹窗/设置页列出待确认请求（过期的顺手清掉）。"""
    with _LOCK:
        t = now()
        for k in [k for k, v in _PENDING.items() if t - v["ts"] > CONFIRM_TTL]:
            _PENDING.pop(k, None)
        return [{"nonce": k, "ip": v["ip"], "age": int(t - v["ts"])}
                for k, v in list(_PENDING.items())]


def confirm(nonce, allow):
    """用户点同意/拒绝。返回 (ok, ip)；ok=False 表示请求不存在或已过期。

    v1.63：同意时不再把请求「消费掉就没了」，而是移进 _APPROVED 等手机轮询取走
    （见 take_approved）。拒绝则直接丢弃。这样 PC 点「是」之后，手机下一次
    GET /api/pair?poll=<nonce> 能真正拿到 token，而不是第二次 confirm 落空。
    """
    with _LOCK:
        p = _PENDING.pop(str(nonce), None)
        if not p or now() - p["ts"] > CONFIRM_TTL:
            return False, ""
        ip = p["ip"]
        if allow:
            _APPROVED[str(nonce)] = {"ip": ip, "ts": now()}
        _event("pair_allow" if allow else "pair_deny", ip, str(nonce))
        return True, ip


def take_approved(nonce, ip):
    """手机轮询时调用：批准记录存在、未过期、来源 IP 与申请 IP 一致 → True 并删除。

    一次性：取走即删，同一个 nonce 不会发第二次 token。
    来源 IP 不一致时**不删除**（防止别人猜 nonce 把记录烧掉），只返回 False。
    """
    with _LOCK:
        key = str(nonce)
        rec = _APPROVED.get(key)
        if not rec:
            return False
        if now() - rec["ts"] > CONFIRM_TTL:
            _APPROVED.pop(key, None)
            return False
        if str(ip) != rec["ip"]:
            _event("pair_ip_mismatch", str(ip), key)
            return False
        _APPROVED.pop(key, None)
        return True


def take_request(nonce):
    """取一个待确认项的 IP（不消费），供响应里回显给 PC。"""
    with _LOCK:
        p = _PENDING.get(str(nonce))
        return p["ip"] if p else ""


# ---- 失败限速 ---------------------------------------------------------------
def is_locked(ip):
    with _LOCK:
        rec = _FAILS.get(str(ip))
        if not rec:
            return False
        if rec[1] > now():
            return True
        # 只有「确实上过锁且已过期」才清掉；rec[1]==0 表示还在累计失败次数，
        # 不能删，否则每失败一次就被清一次，永远到不了阈值。
        if rec[1] > 0:
            _FAILS.pop(str(ip), None)
        return False


def locked_remaining(ip):
    with _LOCK:
        rec = _FAILS.get(str(ip))
        return max(0, int(rec[1] - now())) if rec else 0


def fail(ip):
    """记一次鉴权失败，达阈值自动上锁。返回是否被锁。"""
    with _LOCK:
        ip = str(ip)
        rec = _FAILS.get(ip)
        # rec[1] 是「锁截止」：0 = 没上锁、正在累计失败；>0 且过期 = 锁已解除。
        # 只有后者才重置计数；原来写 rec[1] <= now() 会把 rec[1]==0 的
        # 累计中记录每次清零，永远到不了阈值（闸门实测抓出来的 bug）。
        if not rec or (rec[1] > 0 and rec[1] <= now()):
            rec = [0, 0.0]
        rec[0] += 1
        if rec[0] >= FAIL_LIMIT:
            rec[1] = now() + LOCK_SECONDS
            rec[0] = 0
        _FAILS[ip] = rec
        _event("auth_fail", ip, str(rec[0]))
        return rec[1] > now()


def success(ip):
    """鉴权成功清掉该 IP 的失败计数。"""
    with _LOCK:
        _FAILS.pop(str(ip), None)
        _event("auth_ok", str(ip), "")


def events():
    with _LOCK:
        return list(_EVENTS)
