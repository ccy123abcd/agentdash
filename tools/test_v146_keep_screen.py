# -*- coding: utf-8 -*-
"""v1.46: "keep screen on" must be a real setting, wired end to end.

Checks the three ends stay in sync:
  - Android: preference key, Bridge method, flag applied/cleared per setting
  - Web: setting tile, toggle handler, wakeLock respects it
  - Server: keep_screen persisted in /api/config (GET + POST)
  - i18n: zh/en label present
"""
import os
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
    print("== v1.46 keep-screen-on gates ==")
    java = read("apk/src/com/agentdash/app/MainActivity.java")
    ck('KEY_KEEP_ON = "keep_screen_on"' in java, "Java preference key")
    ck("keepScreenOnEnabled()" in java, "Java reads the preference")
    ck("applyKeepScreenFlag()" in java, "Java applies flag from preference")
    ck('public void setKeepScreenOn(final boolean on)' in java,
       "Bridge exposes setKeepScreenOn")
    ck("clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)" in java,
       "turning it off clears the flag")
    # onCreate / onStart / onResume / Bridge 必须走偏好，不能写死 addFlags。
    # v1.47 起调用点带 reason 参数（打日志用），所以按带引号的调用数来数。
    applied = java.count('applyKeepScreenFlag("')
    ck(applied >= 4,
       "flag applied in onCreate, onStart, onResume and Bridge", applied)

    html = read("dashboard/index.html")
    ck('data-pref="keep_screen"' in html, "settings tile exists")
    ck("function applyKeepScreen()" in html, "applyKeepScreen defined")
    ck("function setKeepScreen(on)" in html, "toggle handler defined")
    ck("if (k === 'keep_screen')" in html, "tile click routed")
    ck("if (prefOn('keep_screen')) keepAwake();" in html,
       "wakeLock respects the setting")
    ck("AgentDash.setKeepScreenOn" in html, "web calls native bridge")

    srv = read("dashboard/server.py")
    ck('if "keep_screen" in body:' in srv, "server accepts keep_screen")
    ck('"keep_screen": CONFIG.get("keep_screen", True)' in srv,
       "server returns keep_screen default true")

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    zh, en = i18n.UI_ZH, i18n.UI_EN
    ck("keep_screen_label" in zh, "zh label")
    ck("keep_screen_label" in en, "en label")
    ck(i18n.check_parity() == {"zh_only": [], "en_only": [],
                               "tts_zh_only": [], "tts_en_only": []},
       "i18n parity")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
