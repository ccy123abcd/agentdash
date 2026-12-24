#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.54 闸门：版本线统一 + 电脑重启后 USB 晚就绪，手机不再一直停在 WiFi。

验证：
  1) 根 VERSION / rust/VERSION 统一 r0.54，AndroidManifest versionCode 173 / versionName r0.54；
  2) preferUsbAsync() 有界重试（USB_PREFER_TRIES / USB_PREFER_GAP_MS），
     拿到非 USB 地址才重试，已是 USB / 没开 USB 共享 / 电脑不可达立即退出；
  3) 并发保护含 discovering；applyFound() 落在非 USB 地址时补一次 preferUsbAsync()；
  4) discover 仍优先 USB 网段、preferUsbAsync 仍走 discover+applyFound；
  5) MainActivity 无开发机内网 IP 字面量；APK 隐私扫描零命中。
"""
import os
import re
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
    print("== r0.54 unified version + phone prefers USB retry after PC reboot ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(ROOT, "rust", "VERSION")).strip()
    check("VERSION=r0.54", ver == "r0.54", ver)
    check("rust/VERSION=r0.54 与根 VERSION 同步", rver == "r0.54", rver)
    man = text(MAN)
    check("manifest versionCode=173（单调递增）/ versionName=r0.54",
          'android:versionCode="173"' in man and 'android:versionName="r0.54"' in man)

    src = text(SRC)
    check("新增有界重试常量（10 次 × 3000ms）",
          "private static final int USB_PREFER_TRIES = 10;" in src
          and "private static final int USB_PREFER_GAP_MS = 3000;" in src)

    pref = src[src.find("private void preferUsbAsync()"):src.find("private String usbTetherPrefix()")]
    check("preferUsbAsync 有界重试循环",
          "for (int i = 0; i < USB_PREFER_TRIES; i++)" in pref
          and "Thread.sleep(USB_PREFER_GAP_MS)" in pref
          and "prefer usb retry " in pref)
    check("拿到非 USB 地址才重试；已是 USB / 没开共享 / 不可达立即退出",
          "if (best == null || best.indexOf(':') <= 0) break;" in pref
          and "if (!pre.isEmpty() && best.startsWith(pre)) break;" in pref
          and "if (pre.isEmpty() && !hasUsbTetherIface()) break;" in pref
          and "private boolean hasUsbTetherIface()" in src)
    check("并发保护含 discovering",
          "if (preferring || discovering) return;" in pref)
    check("仍走 discover() + applyFound()",
          "best = discover();" in pref and "applyFound(addr);" in pref
          and "candidateIps()" not in pref)

    found = src[src.find("private void applyFound(String addr)"):src.find("private static class PairResult")]
    check("applyFound 落在非 USB 地址时补一次 preferUsbAsync()",
          "if (usbPrefix.isEmpty() || !ip.startsWith(usbPrefix)) {" in found
          and "preferUsbAsync();" in found)

    disc = src[src.find("private String discover()"):src.find("private void sendProbe")]
    check("discover 仍优先 USB 网段响应并保留 WiFi 首包兜底",
          "usbPrefix = usbTetherPrefix()" in disc and "addr.startsWith(usbPrefix)" in disc
          and "String found = usbBest != null ? usbBest : first;" in disc)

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
