# -*- coding: utf-8 -*-
"""v1.60 静态闸门 + 行为单测：UDP 发现按请求来源链路回地址。

事故：休眠恢复后 Windows 弹「USB 网络连接」确认框，用户没点之前
RNDIS 网段不通，但网卡还挂着旧 IP。旧逻辑无条件把 USB IP 回给手机，
手机只有 WiFi，拿到连不上的地址一直卡在「正在寻找电脑」，
必须手动点掉弹窗才恢复。

修复：netinfo.reply_ip_for() 按请求来源 IP 判断链路 ——
  · USB 网段来的请求回 USB（保留 USB 优先）
  · WiFi 网段来的请求回 WiFi（本次修复点）
  · 认不出来源按系统路由，最后才兜底
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
sys.path.insert(0, DASH)

import netinfo  # noqa: E402


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


server = read(os.path.join(DASH, "server.py"))
ni_src = read(os.path.join(DASH, "netinfo.py"))

ok = []


def check(name, cond):
    ok.append(bool(cond))
    print(("  [OK] " if cond else "  [FAIL] ") + name)


print("v1.60 UDP 发现按来源链路回地址 闸门")
check("netinfo.reply_ip_for 存在", hasattr(netinfo, "reply_ip_for"))
check("netinfo.link_of_in 存在", hasattr(netinfo, "link_of_in"))
check("server 调用 reply_ip_for", "netinfo.reply_ip_for(" in server)
check("server 不再无条件 usb or local_ip_for",
      'netinfo.info()["usb"] or local_ip_for' not in server)
check("link_of 复用 link_of_in", "return link_of_in(ip, info())" in ni_src)
check("回包仍带实际端口 PORT", "DISCOVER_RSP + f\"{ip}:{PORT}\"" in server)

# ---- 行为单测：注入网卡数据，验证各链路的回包地址 -------------------------
# 场景 A：休眠恢复故障态 —— PC 的 RNDIS 挂着旧 IP（192.168.42.148），
#         但手机只有 WiFi（192.168.55.83）在发包。必须回 WiFi，不能回 USB。
fault = {"usb": "192.168.42.148", "wifi": "192.168.55.103"}
check("A 休眠恢复:WiFi来源回WiFi(不回失效USB)",
      netinfo.reply_ip_for("192.168.55.83", data=fault,
                           via="192.168.55.103") == "192.168.55.103")

# 场景 B：USB 共享正常 —— 手机从 USB 网段发包，仍回 USB（保留 USB 优先）
check("B USB来源回USB(保留USB优先)",
      netinfo.reply_ip_for("192.168.42.126", data=fault,
                           via="192.168.42.148") == "192.168.42.148")

# 场景 C：只有 WiFi，没有 USB 网卡 —— 回 WiFi
wifi_only = {"usb": "", "wifi": "192.168.55.103"}
check("C 无USB网卡:WiFi来源回WiFi",
      netinfo.reply_ip_for("192.168.55.83", data=wifi_only,
                           via="192.168.55.103") == "192.168.55.103")

# 场景 D：跨网段（手机在别的网段，经路由）—— 认不出链路，按系统路由 via
check("D 跨网段:按系统路由 via",
      netinfo.reply_ip_for("172.20.10.5", data=fault,
                           via="192.168.55.103") == "192.168.55.103")

# 场景 E：认不出且无 via —— 最后兜底 USB
check("E 认不出且无via:兜底USB",
      netinfo.reply_ip_for("172.20.10.5", data=fault, via=None)
      == "192.168.42.148")

# 场景 F：认不出、无 via、也无 USB —— 兜底 WiFi
check("F 无via无USB:兜底WiFi",
      netinfo.reply_ip_for("172.20.10.5", data=wifi_only, via=None)
      == "192.168.55.103")

# 链路判断纯函数
check("link_of_in 认 USB", netinfo.link_of_in("192.168.42.126", fault) == "usb")
check("link_of_in 认 WiFi", netinfo.link_of_in("192.168.55.83", fault) == "wifi")
check("link_of_in 认 other", netinfo.link_of_in("8.8.8.8", fault) == "other")

print("\n%d/%d 通过" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
