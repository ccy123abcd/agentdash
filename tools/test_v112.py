#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.12 验收测试：手机网络共享三态设置（auto / always / never）。

全部用 mock 隔离真实 adb / RNDIS / ping —— 测试不会开关手机网络共享，
不会影响正在推流的 USB 麦克风。覆盖：
  1. watchdog 从 apps.json 读三态，坏值/缺项/损坏文件回落 auto
  2. never  -> 不发出任何 adb 命令，也绝不主动关已开的 RNDIS
  3. always -> 跳过 WiFi 探测，直接下发 setFunctions
  4. auto   -> 保持 v0.46 原行为：WiFi 通就不开，不通才开
  5. rndis0 已有 IP 时三种模式都不重复下发
  6. server 白名单 / GET+POST 回包 / 前端 UI / i18n / 出厂配置接线
"""
import os
import sys
import json
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import watchdog                                      # noqa: E402
import i18n                                          # noqa: E402

PASS = 0
FAIL = 0


def ck(cond, name):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name)


class FakeResult:
    def __init__(self, out="", rc=0):
        self.stdout = out.encode("utf-8", "ignore")
        self.returncode = rc


def run_case(mode_val="auto", omit=False, corrupt=False,
             rndis_up=False, wifi_ok=True):
    """跑一次 ensure_usb_tether(force=True)，返回 (捕获到的命令列表, 读到的模式)。"""
    tmp = tempfile.mkdtemp(prefix="ad_v112_")
    cfg = os.path.join(tmp, "apps.json")
    obj = {} if omit else {"usb_tether": mode_val}
    with open(cfg, "w", encoding="utf-8") as f:
        if corrupt:
            f.write("{broken")
        else:
            json.dump(obj, f)
    fake_adb = os.path.join(tmp, "adb.exe")
    with open(fake_adb, "wb") as f:
        f.write(b"fake adb")

    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        if argv and argv[0] == fake_adb:
            joined = " ".join(argv[1:])
            if argv[1:] == ["devices"]:
                return FakeResult("List of devices attached\n0123456789\tdevice\n")
            if "rndis0" in joined:
                return FakeResult("inet 203.0.113.2/24 brd 203.0.113.255\n" if rndis_up else "")
            if "wlan0" in joined:
                return FakeResult("inet 203.0.113.3/24 brd 203.0.113.255\n")
            return FakeResult("")
        if argv and argv[0] == "ping":
            return FakeResult("", 0 if wifi_ok else 1)
        return FakeResult("")

    old = (watchdog.DASH, watchdog.ADB, watchdog.subprocess.run)
    watchdog.DASH, watchdog.ADB = tmp, fake_adb
    watchdog.subprocess.run = fake_run
    try:
        mode = watchdog._usb_tether_mode()
        watchdog.ensure_usb_tether(force=True)
    finally:
        watchdog.DASH, watchdog.ADB, watchdog.subprocess.run = old
    return calls, mode


def has_open(calls):
    return any("setFunctions" in " ".join(c) for c in calls)


def has_wlan_probe(calls):
    return any("wlan0" in " ".join(c) for c in calls)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


print("\n[1] apps.json 读值与容错")
for val in ("auto", "always", "never"):
    _, mode = run_case(mode_val=val)
    ck(mode == val, "读取 %s" % val)
_, mode = run_case(omit=True)
ck(mode == "auto", "缺键回落 auto")
_, mode = run_case(mode_val="garbage")
ck(mode == "auto", "非法值回落 auto")
_, mode = run_case(mode_val=123)
ck(mode == "auto", "非字符串回落 auto")
_, mode = run_case(corrupt=True)
ck(mode == "auto", "损坏文件回落 auto")
_, mode = run_case(mode_val="AUTO")
ck(mode == "auto", "大小写不符回落 auto")

print("\n[2] never：不自动开，也不主动关")
calls, _ = run_case(mode_val="never", rndis_up=False, wifi_ok=False)
ck(not calls, "never 不发出任何 adb 命令")
ck(not has_open(calls), "never 不下发 setFunctions")
calls, _ = run_case(mode_val="never", rndis_up=True)
ck(not has_open(calls), "never 不关闭已开的 RNDIS（保住 USB 麦克风）")

print("\n[3] always：手机在线就开，跳过 WiFi 探测")
calls, _ = run_case(mode_val="always", rndis_up=False, wifi_ok=True)
ck(has_open(calls), "always 在 WiFi 通的情况下仍下发 setFunctions")
ck(not has_wlan_probe(calls), "always 跳过 wlan0 探测")
calls, _ = run_case(mode_val="always", rndis_up=True)
ck(not has_open(calls), "always 在 RNDIS 已有时不重复下发")

print("\n[4] auto：保持 v0.46 原行为")
calls, _ = run_case(mode_val="auto", rndis_up=False, wifi_ok=True)
ck(has_wlan_probe(calls), "auto 探测 wlan0")
ck(not has_open(calls), "auto + WiFi 通 -> 不开 RNDIS")
calls, _ = run_case(mode_val="auto", rndis_up=False, wifi_ok=False)
ck(has_open(calls), "auto + WiFi 不通 -> 开 RNDIS（兜底）")
calls, _ = run_case(mode_val="auto", rndis_up=True)
ck(not has_open(calls), "auto + RNDIS 已开 -> 不重复下发")

print("\n[5] 服务端接线")
srv = read("dashboard/server.py")
ck('CONFIG["usb_tether"] = (CONFIG.get("usb_tether")' in srv, "启动规范化默认值")
ck('if "usb_tether" in body:' in srv, "apply_config 白名单")
ck('body["usb_tether"] in ("auto", "always", "never")' in srv, "只收三种合法值")
ck(srv.count('"usb_tether": CONFIG.get("usb_tether", "auto")') == 2,
   "GET /api/config 与 POST 回包都带 usb_tether")

print("\n[6] 前端接线")
html = read("dashboard/index.html")
ck('id="usbTetherGrid"' in html, "设置页三态控件")
ck(html.count('data-tether=') == 3, "三个选项 auto/always/never")
ck('function renderUsbTether()' in html, "渲染函数")
ck('renderUsbTether();' in html, "renderSettings 调用")
ck('if (j.usb_tether !== undefined) CFG.usb_tether = j.usb_tether;' in html,
   "配置回包同步到前端 CFG")
ck('saveCfg({usb_tether: val})' in html, "点击写回 apps.json")
ck('usb_tether_hint_\' + mode' in html, "按模式切换说明文案")

print("\n[7] 中英文案与出厂配置")
par = i18n.check_parity()
ck(not any(par.values()), "check_parity 四项全空")
for k in ("set_usb_tether", "set_usb_tether_hint", "usb_tether_auto",
          "usb_tether_always", "usb_tether_never", "usb_tether_hint_auto",
          "usb_tether_hint_always", "usb_tether_hint_never"):
    ck(k in i18n.UI_ZH and k in i18n.UI_EN, "i18n 键 %s 中英都有" % k)
pkg = read("package_pc.py")
ck('"usb_tether": "auto"' in pkg, "出厂配置默认 auto")

print("\n===== %d passed, %d failed =====" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
