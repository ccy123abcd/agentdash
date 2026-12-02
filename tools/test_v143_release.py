# -*- coding: utf-8 -*-
"""v1.43: enforce one version across repo tag and all four deliverables.

Before build:  runtime/python/python.exe tools/test_v143_release.py
After build:   runtime/python/python.exe tools/test_v143_release.py --artifacts
"""
import os
import subprocess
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
    print("== v1.43 four-artifact version gates ==")
    version = read("VERSION").strip()
    ck(version == "1.43", "VERSION is 1.43", version)

    tag = subprocess.run(
        ["git", "describe", "--tags", "--abbrev=0"], cwd=ROOT,
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    ck(tag.stdout.strip() == "v1.43", "latest tag is v1.43", tag.stdout.strip())

    manifest = read("apk/AndroidManifest.xml")
    ck('android:versionCode="143"' in manifest, "APK versionCode 143")
    ck('android:versionName="1.43"' in manifest, "APK versionName 1.43")
    ck('package="com.agentdash.app"' in manifest, "Android package com.agentdash.app")

    eula = read("installer/EULA.txt")
    ck("Please read before installing / 版本 v1.43" in eula, "EULA stamp v1.43")
    ck("Third-party components (v1.43)" in eula, "English third-party title v1.43")
    ck("第三方组件说明（v1.43）" in eula, "Chinese third-party title v1.43")

    iss = read("installer/AgentDash-Setup-v1.43.iss")
    ck('#define MyAppVersion "1.43"' in iss, "setup script version 1.43")
    ck("OutputBaseFilename=AgentDash-Setup-v1.43" in iss,
       "setup output AgentDash-Setup-v1.43")
    ck("AgentDash-v1.43" in iss, "setup source AgentDash-v1.43")

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    ck(parity == {"zh_only": [], "en_only": [],
                  "tts_zh_only": [], "tts_en_only": []}, "i18n parity", parity)

    if "--artifacts" in sys.argv:
        artifacts = [
            "dist/AgentDash-v1.43.apk",
            "dist/AgentDash-Play-v1.43.apk",
            "dist/AgentDash-v1.43.aab",
            "dist/AgentDash-PC-v1.43.zip",
            "installer/output/AgentDash-Setup-v1.43.exe",
        ]
        for rel in artifacts:
            p = os.path.join(ROOT, rel)
            ck(os.path.isfile(p) and os.path.getsize(p) > 0,
               "artifact exists: " + rel,
               os.path.getsize(p) if os.path.isfile(p) else "missing")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
