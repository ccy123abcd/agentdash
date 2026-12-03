# -*- coding: utf-8 -*-
"""v1.44: Play AAB gate after targetSdk 34 -> 36.

Run before build:  runtime/python/python.exe tools/test_v144_aab.py
Run after build:   runtime/python/python.exe tools/test_v144_aab.py --aab
"""
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = 0
FAIL = 0
VERSION = "1.44"
CODE = "144"
TARGET = "36"
PKG = "com.agentdash.app"
AAB = os.path.join(ROOT, "dist", "AgentDash-v1.44.aab")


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
    print("== v1.44 Play AAB gates ==")
    ck(read("VERSION").strip() == VERSION, "VERSION is " + VERSION,
       read("VERSION").strip())
    tag = subprocess.run(["git", "describe", "--tags", "--abbrev=0"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    ck(tag.stdout.strip() == "v" + VERSION, "latest tag is v" + VERSION,
       tag.stdout.strip())

    manifest = read("apk/AndroidManifest.xml")
    ck('android:versionCode="%s"' % CODE in manifest, "versionCode " + CODE)
    ck('android:versionName="%s"' % VERSION in manifest, "versionName " + VERSION)
    ck('android:targetSdkVersion="%s"' % TARGET in manifest,
       "targetSdkVersion " + TARGET)
    ck('android:minSdkVersion="24"' in manifest, "minSdkVersion unchanged 24")
    ck('package="%s"' % PKG in manifest, "package unchanged " + PKG)

    builder = read("apk/build.py")
    ck(builder.count('"--target-sdk-version", "%s"' % TARGET) == 2,
       "both aapt2 link calls use targetSdk " + TARGET,
       builder.count('"--target-sdk-version", "%s"' % TARGET))
    ck('"--target-sdk-version", "34"' not in builder,
       "no stale aapt2 targetSdk 34")

    if "--aab" in sys.argv:
        apk = os.path.join(ROOT, "dist", "AgentDash-v1.44.apk")
        ck(os.path.isfile(apk) and os.path.getsize(apk) > 0,
           "paired APK exists: dist/AgentDash-v1.44.apk",
           os.path.getsize(apk) if os.path.isfile(apk) else "missing")
        ck(os.path.isfile(AAB) and os.path.getsize(AAB) > 0,
           "AAB exists: dist/AgentDash-v1.44.aab",
           os.path.getsize(AAB) if os.path.isfile(AAB) else "missing")
        if not os.path.isfile(AAB):
            print("\n%d passed, %d failed" % (PASS, FAIL))
            return 1

        dev = os.environ.get("AGENTDASH_TOOLCHAIN_DIR") or r"E:/AndroidDev"
        java = os.path.join(dev, "jdk", "jdk-17.0.20.1+1", "bin", "java.exe")
        bt = os.path.join(dev, "bundletool", "bundletool.jar")
        if not os.path.isfile(java):
            import glob
            hits = glob.glob(os.path.join(dev, "jdk", "jdk-*", "bin", "java.exe"))
            java = hits[0] if hits else java
        queries = (
            ("/manifest/@package", PKG, "AAB package"),
            ("/manifest/@android:versionCode", CODE, "AAB versionCode"),
            ("/manifest/@android:versionName", VERSION, "AAB versionName"),
            ("/manifest/uses-sdk/@android:targetSdkVersion", TARGET, "AAB targetSdkVersion"),
            ("/manifest/uses-sdk/@android:minSdkVersion", "24", "AAB minSdkVersion"),
        )
        for xpath, expected, label in queries:
            p = subprocess.run([java, "-jar", bt, "dump", "manifest",
                                "--bundle=" + AAB.replace("\\", "/"),
                                "--xpath=" + xpath],
                               cwd=ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            got = (p.stdout or "").strip()
            ck(p.returncode == 0 and got == expected, label + " = " + expected, got)

        with zipfile.ZipFile(AAB) as z:
            dex = [n for n in z.namelist() if n.endswith(".dex")]
            hits = {}
            for n in dex:
                raw = z.read(n).lower()
                for w in ("stripe", "checkout", "payment", "buy"):
                    hits[w] = hits.get(w, 0) + raw.count(w.encode())
        ck(bool(dex), "AAB contains dex", dex)
        for w in ("stripe", "checkout", "payment", "buy"):
            ck(hits.get(w, 0) == 0, "dex has no '%s'" % w, hits.get(w, 0))

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
