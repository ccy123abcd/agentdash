# -*- coding: utf-8 -*-
"""v1.63 配对端到端闸门：真 HTTP 请求打真 Handler，不是看源码字符串。

为什么单独建这个文件：
  v1.61 的 test_v161_security.py 全是静态断言（"源码里有这行"），
  结果 _pair_prompt 点同意后把 pending 消费掉、轮询再 confirm 必然落空
  这种「代码写着对、跑起来错」的问题一条都没抓到，被 Morty 实测打回。
  这里把 server.Handler 真起在 127.0.0.1 的随机端口上，走完整 HTTP 链路。

覆盖（对应 Morty 2026-12-11 的三条必修）：
  ① 开窗口 → 申请 → PC 点同意 → 轮询拿到 token；拒绝/超时 → 403；
     同一个 nonce 只能取一次；来源 IP 与申请 IP 不一致不给。
  ② /setup 在窗口开着时也不给 token（只认本机或已配对 ?k=）。
  ③ 老 APK 首帧不被握手吃掉（真 socketpair，按字节核对）。
  ④ 新 APK 的 AGENTAUTH 行只消费这一行，后面的帧完整留给解析器。

只读源码 + 本机回环，不连真机、不碰线上实例、不写任何状态文件。
"""
import http.client
import json
import os
import socket
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- 起真服务
import server                      # noqa: E402  只导入，不跑 main()，不绑 8865
import pair_auth                   # noqa: E402
import bridge_auth                 # noqa: E402
from http.server import ThreadingHTTPServer   # noqa: E402

server.Handler.log_message = lambda *a, **k: None   # 静音访问日志


class _FakeUser32(object):
    """替掉 PC 弹窗：MessageBoxW 返回 6(IDYES) / 7(IDNO)，不阻塞测试。"""

    def __init__(self):
        self.answer = 6

    def MessageBoxW(self, *a):
        return self.answer


_fake_ui = _FakeUser32()
server.ctypes.windll.user32 = _fake_ui

_srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
_PORT = _srv.server_address[1]
threading.Thread(target=_srv.serve_forever, daemon=True).start()


class _LanHandler(server.Handler):
    """伪装成局域网来源（10.1.1.50），用来验 /setup 对**非本机**的行为。

    BaseRequestHandler.__init__ 先赋 client_address 再调 setup()，
    所以这里改 setup 就能改掉 handler 眼里的来源地址。
    """

    def setup(self):
        super(_LanHandler, self).setup()
        self.client_address = ("10.1.1.50", 51234)


_lan_srv = ThreadingHTTPServer(("127.0.0.1", 0), _LanHandler)
_LAN_PORT = _lan_srv.server_address[1]
threading.Thread(target=_lan_srv.serve_forever, daemon=True).start()


def req(path, token=None, port=None):
    c = http.client.HTTPConnection("127.0.0.1", port or _PORT, timeout=10)
    h = {"X-Token": token} if token else {}
    try:
        c.request("GET", path, headers=h)
        r = c.getresponse()
        return r.status, r.read().decode("utf-8", "ignore")
    finally:
        c.close()


def poll_until_ready(nonce, want=200, tries=60):
    """PC 弹窗在后台线程里跑，轮询几次等它落地（最多约 3 秒）。"""
    last = (0, "")
    for _ in range(tries):
        last = req("/api/pair?poll=" + nonce)
        if last[0] == want:
            return last
        time.sleep(0.05)
    return last


def ask_for_token():
    """发一次申请，返回 (状态码, 响应体, nonce)。"""
    st, body = req("/api/pair")
    try:
        nonce = json.loads(body).get("poll", "")
    except Exception:
        nonce = ""
    return st, body, nonce


# ---------------------------------------------------------------- ① 配对主链路
pair_auth._FAILS.clear()
pair_auth.close_window()
pair_auth._PENDING.clear()
pair_auth._APPROVED.clear()

st, body = req("/api/pair")
ok("窗口关闭时申请被拒", st == 403 and "pair_locked" in body, "%s %s" % (st, body[:80]))
ok("窗口关闭时响应不含token", server.TOKEN not in body, body[:80])

pair_auth.open_window(60)
pair_auth._FAILS.clear()

# --- 同意 ---
_fake_ui.answer = 6
st, body, nonce = ask_for_token()
ok("窗口内申请返回pending", st == 200 and nonce != "", "%s %s" % (st, body[:120]))
ok("pending响应不带token", server.TOKEN not in body, body[:80])

st2, body2 = poll_until_ready(nonce)
got = ""
try:
    got = json.loads(body2).get("token", "")
except Exception:
    pass
ok("PC点同意后轮询拿到token", st2 == 200 and got == server.TOKEN,
   "%s %s" % (st2, body2[:100]))
# v1.61 的取舍是「新 token 128 位、老 token 原样保留不轮换」（避免已配对手机被锁门），
# 所以本机可能是 16 位老 token；这里只保证不是空/不是极短。
ok("token非空且长度合理", len(got) >= 16, "len=%d" % len(got))

# 同一个 nonce 再取一次必须失败（一次性消费）
st3, body3 = req("/api/pair?poll=" + nonce)
ok("同一nonce只能取一次", st3 == 403 and "pair_pending" in body3,
   "%s %s" % (st3, body3[:80]))

# --- 拒绝 ---
pair_auth._FAILS.clear()
_fake_ui.answer = 7
st, body, nonce = ask_for_token()
ok("拒绝场景仍先返回pending", st == 200 and nonce != "", "%s" % body[:80])
st4, body4 = poll_until_ready(nonce, want=403)
ok("PC点拒绝后轮询403", st4 == 403 and "pair_pending" in body4,
   "%s %s" % (st4, body4[:80]))
ok("拒绝后不发token", server.TOKEN not in body4, body4[:80])

# --- 已配对设备带正确 token 自愈放行（不受窗口管辖）---
pair_auth.close_window()
pair_auth._FAILS.clear()
st5, body5 = req("/api/pair", token=server.TOKEN)
ok("已配对设备窗口外仍能取token", st5 == 200 and server.TOKEN in body5,
   "%s %s" % (st5, body5[:80]))
pair_auth.close_window()
pair_auth._FAILS.clear()

# ---------------------------------------------------------------- ② 批准记录本身
# 纯函数层：来源 IP 不一致 / 过期
pair_auth.open_window(60)
pair_auth.create_request("10.1.1.9", "n-ip")
pair_auth.confirm("n-ip", True)
ok("别人IP取不走", pair_auth.take_approved("n-ip", "10.9.9.9") is False)
ok("IP不符不销毁记录", pair_auth.take_approved("n-ip", "10.1.1.9") is True)

pair_auth.create_request("10.1.1.9", "n-exp")
pair_auth.confirm("n-exp", True)
_old = pair_auth.CONFIRM_TTL
pair_auth.CONFIRM_TTL = -1          # 立刻算过期
ok("过期批准取不走", pair_auth.take_approved("n-exp", "10.1.1.9") is False)
pair_auth.CONFIRM_TTL = _old

pair_auth.create_request("10.1.1.9", "n-deny")
pair_auth.confirm("n-deny", False)
ok("拒绝的请求取不走", pair_auth.take_approved("n-deny", "10.1.1.9") is False)

pair_auth.close_window()
pair_auth._PENDING.clear()
pair_auth._APPROVED.clear()

# ---------------------------------------------------------------- ③ /setup 泄凭证
# 非本机来源（伪装 10.1.1.50）：窗口开着也不许给 token，这是 Morty 打回的第 2 条。
pair_auth.open_window(60)
st6, body6 = req("/setup", port=_LAN_PORT)
ok("局域网来源窗口开着也不发token", server.TOKEN not in body6, "len=%d" % len(body6))

st6b, body6b = req("/setup?k=" + server.TOKEN, port=_LAN_PORT)
ok("局域网来源已配对时给token", server.TOKEN in body6b, "len=%d" % len(body6b))

pair_auth.close_window()
st6c, body6c = req("/setup", port=_LAN_PORT)
ok("局域网来源窗口关着不发token", server.TOKEN not in body6c, "len=%d" % len(body6c))

# 本机（127.0.0.1）照旧给 —— 托盘是从本机打开 /setup 的
st7, body7 = req("/setup")
ok("本机不带k也给token", server.TOKEN in body7, "len=%d" % len(body7))

st7b, body7b = req("/setup?k=" + server.TOKEN)
ok("本机带正确k也给token", server.TOKEN in body7b, "len=%d" % len(body7b))

src = read("dashboard/server.py")
# 静态锁死：trusted 表达式里不许再出现窗口判断
_trusted_line = [ln for ln in src.splitlines() if ln.strip().startswith("trusted =")]
_local_line = [ln for ln in src.splitlines() if ln.strip().startswith("local =")]
ok("/setup可信判定不含窗口", bool(_trusted_line) and
   all("window_open" not in ln for ln in _trusted_line), str(_trusted_line))
ok("/setup只认本机或已配对", bool(_trusted_line) and bool(_local_line) and
   any('"127.0.0.1"' in ln for ln in _local_line) and
   all("window_open" not in ln for ln in _local_line),
   str(_local_line) + " | " + str(_trusted_line))

# ---------------------------------------------------------------- ④ 桥握手不吃首帧
bridge_auth.configure("TESTTOKEN1234567890")
pair_auth.open_window(60)


def handshake_case(payload, allow_legacy=True):
    a, b = socket.socketpair()
    try:
        a.sendall(payload)
        res = bridge_auth.read_handshake(b, allow_legacy)
        b.settimeout(0.5)
        try:
            rest = b.recv(65536)
        except Exception:
            rest = b""
        return res, rest
    finally:
        a.close()
        b.close()


frame = b"\x00\x00\x00\xd0" + b"\xff\xd8" + b"J" * 200      # 4B 长度 + JPEG 头
(res, rest) = handshake_case(frame)
ok("老APK帧被放行", res == (True, True), str(res))
ok("老APK首帧一字节不少", rest == frame, "剩余 %d / 原 %d" % (len(rest), len(frame)))

mic_head = bytes(range(20))
(res, rest) = handshake_case(mic_head)
ok("老APK麦克风20字节完整", res == (True, True) and rest == mic_head,
   "剩余 %d" % len(rest))

(res, rest) = handshake_case(b"AGENTAUTH TESTTOKEN1234567890\n" + frame)
ok("新APK正确token放行", res == (True, False), str(res))
ok("新APK握手后帧仍完整", rest == frame, "剩余 %d" % len(rest))

(res, rest) = handshake_case(b"AGENTAUTH WRONGTOKEN\n" + frame)
ok("新APK错token断开", res == (False, False), str(res))

pair_auth.close_window()
(res, rest) = handshake_case(frame)
ok("窗口外老APK断开", res == (False, False), str(res))
ok("窗口外也不吞帧", rest == frame, "剩余 %d" % len(rest))

bridge_auth.configure("")
pair_auth._PENDING.clear()
pair_auth._APPROVED.clear()

# ---------------------------------------------------------------- ⑤ 源码级接线锁
ok("server不再有独立批准集合",
   "_PAIR_APPROVED = " not in src and "_PAIR_APPROVED.add" not in src,
   "注释里提旧名字不算")
ok("轮询走一次性消费", "pair_auth.take_approved(nonce, src)" in src)
ok("点同意统一由pair_auth记批准", "pair_auth.confirm(nonce, ret == 6)" in src)

_block = src[src.find('if u.path == "/api/pair":'):]
_block = _block[:_block.find('if u.path in ("/api/apk/latest"')]
ok("轮询分支在窗口判断之前",
   _block.find("take_approved") > -1 and
   _block.find("take_approved") < _block.find("if not pair_auth.window_open()"),
   "take=%d window=%d" % (_block.find("take_approved"),
                          _block.find("if not pair_auth.window_open()")))

# ---------------------------------------------------------------- 收尾
try:
    _srv.shutdown()
except Exception:
    pass

total = len(PASS) + len(FAIL)
print("=" * 60)
for name, detail in PASS:
    print("  [OK] %s" % name)
for name, detail in FAIL:
    print("  [FAIL] %s | %s" % (name, detail))
print("=" * 60)
print("v1.63 配对端到端闸门：%d/%d 通过" % (len(PASS), total))
if FAIL:
    sys.exit(1)
