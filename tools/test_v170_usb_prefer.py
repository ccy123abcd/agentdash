#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.70 闸门：手机重连后优先 USB 网络共享。

验证：
  1) VERSION=1.70 且 AndroidManifest versionCode/versionName 对齐；
  2) MainActivity 新增 usbTetherPrefix()（识别 rndis/usb 网卡网段）；
  3) discover() 收集响应时优先 USB 共享网段地址，保留 WiFi 首包兜底，TCP 兜底仍在；
  4) preferUsbAsync() 走 discover() + applyFound()，不再用只试 .1/.168 的旧 TCP 循环；
  5) 页面恢复在线（applyPcOnline）时重新选路；applyFound 记住 last_usb_ip，candidateIps 优先试它；
  6) 隐私扫描 apk/dist/agent-dash.apk 零命中。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "apk", "src", "com", "agentdash", "app", "MainActivity.java")
MAN = os.path.join(ROOT, "apk", "AndroidManifest.xml")
APK = os.path.join(ROOT, "apk", "dist", "agent-dash.apk")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    print("== v1.70 phone reconnect prefers USB tethering ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    check("VERSION=1.70", ver == "1.70", ver)
    man = text(MAN)
    check("manifest versionCode=170 / versionName=1.70",
          'android:versionCode="170"' in man and 'android:versionName="1.70"' in man)

    src = text(SRC)
    check("新增 usbTetherPrefix() 识别 rndis/usb 网卡",
          "private String usbTetherPrefix()" in src
          and 'name.startsWith("rndis")' in src and 'name.startsWith("usb")' in src
          and 'dn.contains("rndis")' in src)
    disc = src[src.find("private String discover()"):src.find("private void sendProbe")]
    check("discover 优先 USB 网段响应且保留首个响应兜底",
          "String usbBest = null;" in disc and "usbPrefix = usbTetherPrefix()" in disc
          and "addr.startsWith(usbPrefix)" in disc and "if (first == null) first = addr;" in disc
          and "String found = usbBest != null ? usbBest : first;" in disc)
    check("discover 仍保留 UDP 广播 + TCP 候选兜底",
          "sendProbe(sock, msg, \"255.255.255.255\")" in disc
          and "subnetBroadcasts()" in disc and "List<String> cands = candidateIps();" in disc)
    pref = src[src.find("private void preferUsbAsync()"):src.find("private String usbTetherPrefix()")]
    check("preferUsbAsync 改走 discover() + applyFound()",
          "best = discover();" in pref and "applyFound(addr);" in pref
          and "candidateIps()" not in pref)
    check("页面从离线恢复在线时重新选路",
          "preferUsbAsync();\n            }\n            return;" in src[src.find("private void applyPcOnline"):src.find("private void markConnected")])
    check("applyFound 记住 last_usb_ip；candidateIps 优先试它",
          "KEY_USB_IP" in src and "putString(KEY_USB_IP, ip)" in src
          and "getString(KEY_USB_IP" in src
          and src.find("getString(KEY_USB_IP") > src.find("private List<String> candidateIps()"))
    # 隐私：源码里不许出现开发机内网地址（白名单 192.168.1.1 通用占位除外）
    import re
    ips = [m.group(0) for m in re.finditer(r"\b10\.\d+\.\d+\.\d+\b|\b192\.168\.\d+\.\d+\b", src)
           if m.group(0) != "192.168.1.1"]
    check("MainActivity 无开发机内网 IP 字面量", not ips, str(ips[:3]))

    if os.path.isfile(APK):
        r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                            os.path.join(ROOT, "tools", "scan_private.py"), APK],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("apk/dist/agent-dash.apk 隐私扫描零命中", r.returncode == 0,
              (r.stdout + r.stderr)[-200:])
    else:
        check("apk/dist/agent-dash.apk 存在", False, APK)

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
