# -*- coding: utf-8 -*-
"""v1.57 静态闸门：电脑离线时自动放弃屏幕常亮，电脑回来自动恢复。

只检查「常亮让位」这一条改动，不碰录音 / 相机 / 前台服务：
  - pcOffline 状态存在，且参与 FLAG_KEEP_SCREEN_ON 的判断
  - 进离线页前清标志（必须在 offlineShown 早退之前）
  - 页面真正加载成功后恢复标志
  - MicService 的 PARTIAL_WAKE_LOCK 与 CamService 的 deep standby 没被误删
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "apk", "src", "com", "agentdash", "app")


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


main = read(os.path.join(DASH, "MainActivity.java"))
mic = read(os.path.join(DASH, "MicService.java"))
cam = read(os.path.join(DASH, "CamService.java"))
manifest = read(os.path.join(ROOT, "apk", "AndroidManifest.xml"))

ok = []


def check(name, cond):
    ok.append(bool(cond))
    print(("  [OK] " if cond else "  [FAIL] ") + name)


print("v1.57 离线省电静态闸门")
check("Manifest versionCode=157", 'android:versionCode="157"' in manifest)
check("Manifest versionName=1.57", 'android:versionName="1.57"' in manifest)
check("pcOffline 字段存在", "private volatile boolean pcOffline = false;" in main)
check("常亮判断含 !pcOffline", "keepScreenOnEnabled() && !pcOffline" in main)
check("离线时清标志", 'applyKeepScreenFlag("pc-offline")' in main)
check("在线时恢复标志", 'applyKeepScreenFlag("pc-probe-online")' in main)

# 清标志必须发生在 offlineShown 早退之前，否则第二次离线不会处理
show = main.split("private void showOffline()", 1)[1].split("\n    }", 1)[0]
check("清标志在 offlineShown 早退之前",
      show.find("pc-offline") < show.find("if (offlineShown"))

# v1.57：WebView 只显示缓存页时不会走 showOffline()，恢复必须由原生探活决定
check("原生探活 tick 存在", "private final Runnable pcProbeTick" in main)
check("探活确认离线", 'applyKeepScreenFlag("pc-probe-offline")' in main)
check("探活恢复在线", 'applyKeepScreenFlag("pc-probe-online")' in main)
check("连续失败才判离线", "pcFails >= PC_OFFLINE_TICKS" in main)
check("探活跟随实际端口", "private int basePort()" in main and "tcpAlive(host, port)" in main)
check("onPageFinished 不再决定常亮", "pc-online" not in main)

# 只允许 applyKeepScreenFlag 一处 addFlags，别处直加会绕过离线判断
check("addFlags 只有一处",
      main.count("addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)") == 1)
check("页面侧 wakeLock 兜底释放", "window.releaseAwake" in main)

# 不碰既有省电设计
check("MicService PARTIAL_WAKE_LOCK 保留", "PARTIAL_WAKE_LOCK" in mic)
check("CamService 深度待机保留", "enterDeepStandby" in cam and "pc offline" in cam)

print("结果：%d/%d 通过" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
