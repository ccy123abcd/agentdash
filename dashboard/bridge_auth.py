# -*- coding: utf-8 -*-
"""v1.61：cam/mic 桥的 token 握手（安全修复）。

 Morty 2026-12-10 审计：cam_bridge(8868)/mic_bridge(8869) accept 后只查 license
 不验 token，局域网任何人可推假画面/假音频冒充手机。本模块给两条桥加握手。

 协议（新 APK）：
   TCP 连上后**第一包**发一行 ASCII：AGENTAUTH <token>\n（≤512 字节），
   PC 校验通过才进正常帧/PCM 流程；否则立即断开。

 老 APK 兼容（用户要求不能把已配对手机锁门外）：
   老 APK 第一包是二进制帧（4 字节大端长度 / PCM），不会发 AUTH 行。
   v1.61 放行规则：配对窗口开着时，允许**无握手**连接一次（视为用户正在升级、
   已在 PC 主动开窗口授权），并计一笔日志；窗口外一律断开（fail-closed）。
   取舍：老 APK 需要用户在托盘点一次「允许新设备配对」才能推流，
   更新说明里写清——这是安全修复的必要代价。

 token 由 server.py 启动时 configure(TOKEN) 注入（桥与 server 同进程）。
"""
import os
import threading
import time

MAGIC = b"AGENTAUTH "
MAX_LINE = 512
AUTH_TIMEOUT = 6.0            # 握手等待上限，慢一点兼容弱网

_LOCK = threading.RLock()
_TOKEN = [""]                 # server 注入的本机 token
_LEGACY_ALLOW = [0]           # 老 APK 窗口内放行计数（仅状态显示）
_LOG = []
_HANDSHAKE = "handshake"      # 状态字段名，给桥写 error 用


def configure(token):
    with _LOCK:
        _TOKEN[0] = str(token or "")


def configure_from_env():
    """v1.62：独立进程（mic_worker）没有 server 注入，从环境变量拿同一份 token。

    server.py 启动时会把 token 写进 `AGENTDASH_TOKEN`，mic_bridge 拉起 worker
    时用 `env=dict(os.environ)` 继承下去 —— 不重复读文件、不复制一份 token 逻辑。
    读不到就保持空（fail-closed：宁可不放行，也不 fail-open）。
    """
    t = (os.environ.get("AGENTDASH_TOKEN") or "").strip()
    if t:
        configure(t)
    return t


def verify_line(line):
    """校验一行握手。line 是 bytes（可含尾部 \\n）。返回 bool。"""
    with _LOCK:
        tok = _TOKEN[0]
    if not tok:
        return False
    try:
        s = line.decode("ascii", "ignore").strip()
    except Exception:
        return False
    if not s.startswith(MAGIC.decode("ascii")):
        return False
    got = s[len(MAGIC.decode("ascii")):].strip()
    return got == tok


def read_handshake(conn, allow_legacy):
    """在 _serve_conn 开头调用：读一行握手并校验。

    返回 (ok, legacy)：
      ok     = 是否放行
      legacy = True 表示是老 APK 走窗口放行（调用方可记日志/提示升级）
    读不到 / 超时 / 校验失败 → (False, False)。
    """
    try:
        import pair_auth
    except Exception:
        pair_auth = None
    conn.settimeout(AUTH_TIMEOUT)
    buf = b""
    try:
        while len(buf) < MAX_LINE:
            chunk = conn.recv(1)
            if not chunk:
                break
            buf += chunk
            if chunk == b"\n":
                break
    except Exception:
        buf = b""
    line = buf.strip()
    if line.startswith(MAGIC):
        ok = verify_line(line)
        _note("new" if ok else "bad_token")
        return ok, False
    # 非 AUTH 行：可能是老 APK 的二进制首帧，也可能是攻击者。
    # 只在配对窗口开着时放行一次（用户主动授权 = 正在升级老 APK）。
    if allow_legacy and pair_auth is not None and pair_auth.window_open():
        with _LOCK:
            _LEGACY_ALLOW[0] += 1
        _note("legacy_window")
        return True, True
    _note("reject_no_auth")
    return False, False


def _note(kind):
    _LOG.append({"kind": kind, "ts": time.time()})
    if len(_LOG) > 40:
        del _LOG[:len(_LOG) - 40]


def status():
    with _LOCK:
        return {"legacy_allowed": _LEGACY_ALLOW[0],
                "recent": list(_LOG[-10:])}
