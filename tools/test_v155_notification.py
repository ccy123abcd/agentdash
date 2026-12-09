# -*- coding: utf-8 -*-
"""v1.55 通知权限闸门（LABOR t_c1147cd711c6）

静态核对四件事，不碰真机端口/声卡：
  1. Manifest 声明 POST_NOTIFICATIONS + versionCode/versionName 与 VERSION 一致
  2. MainActivity 在起前台服务前申请 POST_NOTIFICATIONS（13+ 限定），且所有
     start*Service 入口都走过门槛
  3. BootService 渠道 LOW 且用了新 channel id（Android 不会改已存在渠道的重要性）
  4. CamService / MicService 渠道不低于 LOW
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

passed = []


def ck(cond, name, detail=""):
    passed.append(bool(cond))
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           (" | " + detail) if detail else ""))


def read(rel):
    return io.open(os.path.join(ROOT, rel), encoding="utf-8").read()


def main():
    v = read("VERSION").strip()
    vc = int(v.replace(".", ""))
    print("== v1.55 notification gates (VERSION=%s, versionCode=%d) ==" % (v, vc))

    mani = read("apk/AndroidManifest.xml")
    ck('android.permission.POST_NOTIFICATIONS' in mani,
       "POST_NOTIFICATIONS declared in manifest")
    ck('android:versionCode="%d"' % vc in mani, "versionCode %d" % vc)
    ck('android:versionName="%s"' % v in mani, "versionName %s" % v)

    act = read("apk/src/com/agentdash/app/MainActivity.java")
    ck("REQ_NOTIFICATION" in act, "REQ_NOTIFICATION constant")
    ck("android.Manifest.permission.POST_NOTIFICATIONS" in act
       and "requestPermissions" in act, "runtime request of POST_NOTIFICATIONS")
    ck("Build.VERSION.SDK_INT >= 33" in act, "request gated to Android 13+")
    # 门槛必须落在 start*Service 内部，这样所有调用点都覆盖
    for svc in ("startCamService", "startMicService"):
        m = re.search(r"private void " + svc + r"\(\)\s*\{(.*?)\n    \}", act, re.S)
        body = m.group(1) if m else ""
        ck("withNotificationPermission" in body,
           svc + " goes through notification gate")
    ck("pendingAfterNotification" in act and "req == REQ_NOTIFICATION" in act,
       "permission callback resumes pending starts")

    boot = read("apk/src/com/agentdash/app/BootService.java")
    ck('CH = "agentdash_boot2"' in boot, "boot channel id changed (importance can take effect)")
    ck("IMPORTANCE_MIN" not in boot and "IMPORTANCE_LOW" in boot,
       "boot channel MIN -> LOW")

    for name, path in (("cam", "CamService.java"), ("mic", "MicService.java")):
        txt = read("apk/src/com/agentdash/app/" + path)
        m = re.search(r"NotificationManager\.IMPORTANCE_(\w+)", txt)
        imp = m.group(1) if m else "?"
        ck(imp in ("LOW", "DEFAULT", "HIGH", "MAX"),
           "%s channel >= LOW" % name, "IMPORTANCE_" + imp)

    print("\n结果：%d/%d 通过" % (sum(passed), len(passed)))
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
