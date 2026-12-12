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
import socket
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
    """在 _serve_conn 开头调用：判定是不是 AGENTAUTH 握手，并校验。

    返回 (ok, legacy)：
      ok     = 是否放行
      legacy = True 表示是老 APK 走窗口放行（调用方可记日志/提示升级）
    读不到 / 超时 / 校验失败 → (False, False)。

    v1.63 修（Morty 实测：208 字节首帧被全部吞掉、解析器剩余 0 字节）：
      原来逐字节 recv 到 buf，发现不是 AGENTAUTH 就把 buf 丢掉直接放行 ——
      老 APK 的 cam 帧头+JPEG / mic 20 字节握手全被吃掉，桥的解析器必然失步。
      现在先用 MSG_PEEK 只「偷看」不消费：
        · 确认是 AGENTAUTH → 才真正 recv 掉这一行；
        · 不是（老协议）→ 一个字节都不读走，原样留给桥的解析器。
    """
    try:
        import pair_auth
    except Exception:
        pair_auth = None
    try:
        conn.settimeout(AUTH_TIMEOUT)
    except Exception:
        return False, False

    deadline = time.time() + AUTH_TIMEOUT
    head = b""
    while True:
        try:
            head = conn.recv(MAX_LINE, socket.MSG_PEEK)
        except socket.timeout:
            head = b""
        except Exception:
            return False, False
        if not head:
            if time.time() >= deadline:
                _note("reject_no_auth")
                return False, False
            time.sleep(0.02)
            continue
        n = min(len(head), len(MAGIC))
        if head[:n] != MAGIC[:n]:
            break                    # 已经能确定不是 AGENTAUTH（老协议）
        if len(head) >= len(MAGIC):
            break                    # 已能确定是 AGENTAUTH
        if time.time() >= deadline:  # 只来了半行 "AGENT"，等到超时
            _note("reject_no_auth")
            return False, False
        time.sleep(0.02)

    if head[:len(MAGIC)] == MAGIC:
        # 新协议：这一行是我们自己的，放心消费
        line = b""
        try:
            while len(line) < MAX_LINE:
                c = conn.recv(1)
                if not c:
                    break
                line += c
                if c == b"\n":
                    break
        except Exception:
            pass
        ok = verify_line(line)
        _note("new" if ok else "bad_token")
        return ok, False

    # 非 AUTH：可能是老 APK 的二进制首帧，也可能是攻击者。上面全程只 peek，
    # 这里一个字节都没消费，桥的解析器能完整拿到首帧。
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
