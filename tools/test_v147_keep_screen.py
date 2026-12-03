# -*- coding: utf-8 -*-
"""v1.47：常亮标志的生命周期与可观测性闸门。

背景：用户反复报「App 开着过一会儿屏幕还是暗」。v1.46 把常亮做成设置项后，
实测「App 前台不动 14 分钟」不熄屏，说明机制本身有效；剩下要防的是
**界面还看得见、但 Activity 被暂停** 的那段缝（权限弹窗 / 系统 sheet 盖上来）。

v1.47 改法：
  1. 「清标志」从 onPause 挪到 onStop —— onPause 会因为盖了一层还在看的弹窗触发，
     那时窗口仍可见，清了就会在弹窗期间照常超时熄屏。
  2. 加 View 级 `web.setKeepScreenOn(...)` 作第二道保险。
  3. 每次加/清都打 `AgentDashKeep` 日志，带 reason —— 下次再灭能直接查出谁清的。

用法：runtime/python/python.exe tools/test_v147_keep_screen.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = 0
FAIL = 0


def ck(ok, label, actual=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  [OK]  ", label)
    else:
        FAIL += 1
        print("  [FAIL]", label, "->", actual)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def main():
    print("== v1.47 keep-screen lifecycle gates ==")
    java = read("apk/src/com/agentdash/app/MainActivity.java")

    ck("protected void onStart()" in java, "onStart overridden")
    ck("protected void onStop()" in java, "onStop overridden")

    # onStart 里必须加回来
    m = re.search(r"protected void onStart\(\)\s*\{(.*?)\n    \}", java, re.S)
    ck(bool(m) and 'applyKeepScreenFlag("onStart")' in m.group(1),
       "onStart re-applies the flag",
       (m.group(1).strip()[:60] if m else "onStart body not found"))

    # onStop 里不许清：停掉的窗口不可见，留着标志对省电零影响，
    # 清掉只会在下次回来时留出「已 resume、标志还没加」的空档。
    m = re.search(r"protected void onStop\(\)\s*\{(.*?)\n    \}", java, re.S)
    body = m.group(1) if m else ""
    ck(bool(m), "onStop found")
    ck("clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)" not in body,
       "onStop does NOT clear the flag", "still clearing in onStop")
    ck("web.setKeepScreenOn(false)" not in body,
       "onStop does NOT clear the view flag")

    # onPause 里也不许清（v1.47 的核心改动）
    m = re.search(r"protected void onPause\(\)\s*\{(.*?)\n    \}", java, re.S)
    pause = m.group(1) if m else ""
    ck(bool(m), "onPause found")
    ck("clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)" not in pause,
       "onPause no longer clears the flag", "still clearing in onPause")

    # View 级保险
    ck("web.setKeepScreenOn(on)" in java, "window + view both hold the flag")

    # 可观测性
    ck('Log.i("AgentDashKeep"' in java, "flag changes are logged")
    for reason in ('"onCreate"', '"onStart"', '"onResume"', '"settings="'):
        ck(reason in java, "log reason " + reason)

    # 关掉开关仍然能清（别把功能改死）：else 分支里必须有 clearFlags
    ck("clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)" in java,
       "clearing path still exists (setting off)")
    m = re.search(r"private void applyKeepScreenFlag\(String reason\)\s*\{(.*?)\n    \}",
                  java, re.S)
    ck(bool(m) and "clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)"
       in (m.group(1) if m else ""),
       "clear happens in applyKeepScreenFlag else-branch")

    # 前端不变：开关、i18n 仍要在
    html = read("dashboard/index.html")
    ck('data-pref="keep_screen"' in html, "settings tile still there")
    i18n = read("dashboard/i18n.py")
    ck('"keep_screen_label"' in i18n, "i18n label still there")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
