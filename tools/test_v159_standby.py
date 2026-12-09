# -*- coding: utf-8 -*-
"""v1.59 静态闸门：无常驻轮询的屏幕常亮状态机。

核心验收：手机端**不存在任何周期性探活**，状态由两件事驱动：
  1) 页面现有 3 秒 tick -> AgentDash.pcState() 桥接
  2) 用户点亮手机 onResume -> probeOnce() 一次性 TCP 探活
并确认 403（授权锁定）不被当成电脑离线。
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
html = read(os.path.join(ROOT, "dashboard", "index.html"))
manifest = read(os.path.join(ROOT, "apk", "AndroidManifest.xml"))

ok = []


def check(name, cond):
    ok.append(bool(cond))
    print(("  [OK] " if cond else "  [FAIL] ") + name)


print("v1.59 无常驻轮询静态闸门")
check("Manifest versionCode=159", 'android:versionCode="159"' in manifest)
check("Manifest versionName=1.59", 'android:versionName="1.59"' in manifest)

# 关键：常驻轮询必须彻底消失
for token in ("PC_PROBE_MS", "PC_OFFLINE_TICKS", "pcProbeTick", "pcProbing",
              "pcFails", "postDelayed(this"):
    check("无 " + token, token not in main)
check("onCreate 不启动周期探活", "postDelayed(pcProbeTick" not in main)

# 新状态机
check("pcOffline 状态保留", "private volatile boolean pcOffline = false;" in main)
check("常亮判断含 !pcOffline", "keepScreenOnEnabled() && !pcOffline" in main)
check("唯一写入口 applyPcOnline", main.count("private void applyPcOnline(") == 1)
check("probeOnce 存在", "private void probeOnce()" in main)
check("probeOnce 不自调度", "handler.postDelayed(this" not in main.split("private void probeOnce()", 1)[1][:400])
check("onResume 调一次性探活", "probeOnce();" in main)
check("Bridge pcState 桥接", "public void pcState(final boolean online)" in main)
check("addFlags 只有一处", main.count("addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)") == 1)

# 页面侧：借用现成 tick，403 不算离线
check("setOnline 有 reportPc 参数", "function setOnline(ok, label, reportPc)" in html)
check("在线报 pcState(true)", "AgentDash.pcState(true)" in html)
check("离线报 pcState(false)", "AgentDash.pcState(false)" in html)
check("403 不报离线", "T('conn_denied'), false" in html)
check("离线仍连续 2 次迟滞", "OFFLINE_HITS === 2" in html)

# 不碰既有省电设计
check("MicService PARTIAL_WAKE_LOCK 保留", "PARTIAL_WAKE_LOCK" in read(os.path.join(DASH, "MicService.java")))
check("CamService 深度待机保留", "enterDeepStandby" in read(os.path.join(DASH, "CamService.java")))

print("结果：%d/%d 通过" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
