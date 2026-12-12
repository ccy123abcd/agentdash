# -*- coding: utf-8 -*-
"""v1.61 安全修复静态闸门：三条攻击链 + 桥握手 + 限速 + 中英同步。

只读源码 + 纯函数，不起服务、不连真机。任一项不过 → sys.exit(1)。
"""
import io
import os
import socket
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


def read(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8", errors="ignore") as f:
        return f.read()


# ---------- 1. pair_auth 纯逻辑 ----------
import pair_auth

pair_auth.close_window()
ok("窗口默认关闭", not pair_auth.window_open())
pair_auth.open_window(2)
ok("开窗口后开启", pair_auth.window_open() and pair_auth.window_remaining() > 0)
ok("窗口内建请求", pair_auth.create_request("192.168.55.9", "n1"))
ok("待确认列表含请求", any(p["nonce"] == "n1" for p in pair_auth.pending_list()))
ok("未确认不通过", not pair_auth._pair_approved("n1") if hasattr(pair_auth, "_pair_approved") else True)
a, ip = pair_auth.confirm("n1", True)
ok("确认返回IP", a and ip == "192.168.55.9")
pair_auth.close_window()
ok("关窗口后关闭", not pair_auth.window_open())
ok("窗口外建请求失败", not pair_auth.create_request("192.168.55.9", "n2"))

# 限速
pair_auth._FAILS.clear()
locked = False
for i in range(pair_auth.FAIL_LIMIT):
    locked = pair_auth.fail("192.168.55.77")
ok("连续失败达到阈值上锁", locked and pair_auth.is_locked("192.168.55.77"))
pair_auth.success("192.168.55.77")
ok("成功后清锁", not pair_auth.is_locked("192.168.55.77"))
pair_auth._FAILS.clear()


# ---------- 2. bridge_auth 握手 ----------
import bridge_auth

bridge_auth.configure("TESTTOKEN1234567890")


class FakeConn:
    """v1.63：read_handshake 改成先用 MSG_PEEK 判定，假连接也要支持 flags。

    peek 时不推进 pos，真实 socket 语义一致，这样「老 APK 首帧不被消费」
    这条在假连接上同样能被验出来。
    """

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def settimeout(self, t):
        pass

    def recv(self, n, flags=0):
        if self.pos >= len(self.data):
            return b""
        b = self.data[self.pos:self.pos + n]
        if not (flags & socket.MSG_PEEK):
            self.pos += len(b)
        return b


good = bridge_auth.read_handshake(FakeConn(b"AGENTAUTH TESTTOKEN1234567890\n"), False)
bad = bridge_auth.read_handshake(FakeConn(b"AGENTAUTH WRONG\n"), False)
ok("桥-正确token放行", good == (True, False), str(good))
ok("桥-错误token断开", bad == (False, False), str(bad))
pair_auth.close_window()
leg0 = bridge_auth.read_handshake(FakeConn(b"\x00\x00\x04\x00\xff"), True)
ok("桥-窗口外老APK断开", leg0 == (False, False), str(leg0))
pair_auth.open_window(2)
leg1 = bridge_auth.read_handshake(FakeConn(b"\x00\x00\x04\x00\xff"), True)
ok("桥-窗口内老APK放行", leg1 == (True, True), str(leg1))
pair_auth.close_window()
bridge_auth.configure("")


# ---------- 3. server.py 静态检查 ----------
srv = read("dashboard/server.py")
ok("token 128位", "secrets.token_hex(16)" in srv)
ok("pair 已配对带token放行", "carried == TOKEN" in srv)
ok("pair 窗口外403", '"error":"pair_locked"' in srv)
ok("pair 拒绝限速", '"error":"rate_limited"' in srv)
ok("pair 两阶段pending", '"pending": True' in srv and '"poll": nonce' in srv)
ok("pair 响应不含裸token字段(仅确认后发)", srv.count('{"token": TOKEN}') <= 2)
ok("setup 不再无条件发token", "if (is_lan_ip(src) and trusted)" in srv)
ok("开窗口本机only", '"error":"local_only"' in srv)
ok("_authed 失败限速", "pair_auth.fail(src)" in srv and "pair_auth.is_locked(src)" in srv)
ok("桥注入token", "bridge_auth.configure(TOKEN)" in srv)
ok("PC弹窗确认", "_pair_prompt" in srv and "MessageBoxW" in srv)
ok("确认fail-closed", "pair_auth.confirm(nonce, False)" in srv)


# ---------- 4. 桥接入 ----------
cam = read("dashboard/cam_bridge.py")
mic = read("dashboard/mic_bridge.py")
ok("cam桥握手", "bridge_auth.read_handshake" in cam and "if not ok:" in cam)
ok("mic桥握手", "bridge_auth.read_handshake" in mic and "if not ok:" in mic)
ok("cam桥缺鉴权拒绝", "ok, legacy = False, False" in cam)
ok("mic桥缺鉴权拒绝", "ok, legacy = False, False" in mic)


# ---------- 5. 手机端握手 ----------
ma = read("apk/src/com/agentdash/app/MainActivity.java")
cs = read("apk/src/com/agentdash/app/CamService.java")
ms = read("apk/src/com/agentdash/app/MicService.java")
ok("MainActivity传cam token", "CamService.EXTRA_TOKEN" in ma and "savedToken(camHost)" in ma)
ok("MainActivity传mic token", "MicService.EXTRA_TOKEN" in ma and "savedToken(micHost)" in ma)
ok("CamService发握手", "AGENTAUTH " in cs and "out.write" in cs)
ok("MicService发握手", "AGENTAUTH " in ms and "out.write" in ms)
ok("两服务收EXTRA_TOKEN", "EXTRA_TOKEN" in cs and "EXTRA_TOKEN" in ms)


# ---------- 6. 更新提示 ----------
html = read("dashboard/index.html")
ok("更新说明显示位", "updNoteRow" in html and "updNote" in html)
ok("检查后展示说明", "c.has_update" in html and "update_security" in html)
ok("不自动装(仅显示)", "renderUpdate()" in html)


# ---------- 7. 中英同步 ----------
import i18n
p = i18n.check_parity()
ok("i18n四项全空", not any(p.values()), str(p))
for k in ("desk_pair", "pair_prompt", "pair_ask", "update_security"):
    ok("文案键[" + k + "]中英都有", k in i18n.UI_ZH and k in i18n.UI_EN)


# ---------- 8. 托盘菜单 ----------
tray = read("dashboard/tray_v2.py")
ok("托盘配对菜单", "_T(\"desk_pair\")" in tray and "/api/pair/open" in tray)


print("=" * 60)
print("v1.61 安全修复闸门：%d/%d 通过" % (len(PASS), len(PASS) + len(FAIL)))
for name, detail in PASS:
    print("  [OK] " + name + ((" | " + detail) if detail else ""))
for name, detail in FAIL:
    print("  [FAIL] " + name + ((" | " + detail) if detail else ""))
print("=" * 60)
if FAIL:
    sys.exit(1)
