# -*- coding: utf-8 -*-
"""v1.40: static gates for the merged Setup exe.

Do not claim a clean-machine install from this script: it only checks that the
installer source wires the pinned OBS installer silently and does NOT bundle
VB-CABLE. A real Setup run still needs a clean Windows VM.
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISS = os.path.join(ROOT, "installer", "AgentDash-Setup-v1.40.iss")
FETCH = os.path.join(ROOT, "installer", "fetch_deps.py")
DEPS = os.path.join(ROOT, "installer", "deps",
                    "OBS-Studio-33.0.3-Windows-x64-Installer.exe")
SHA = "700be33c01468c2a1e43820bbcc49ba914f570f0f82250022bb680fba43b2a67"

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


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    print("== v1.40 installer static checks ==")
    ck(os.path.isfile(ISS), "v1.40 .iss exists")
    if not os.path.isfile(ISS):
        return 1
    s = read(ISS)
    ck("PrivilegesRequired=admin" in s, "single elevated prompt for OBS driver")
    ck("OBS-Studio-33.0.3-Windows-x64-Installer.exe" in s, "pinned OBS installer referenced")
    ck('Parameters: "/S"' in s, "OBS NSIS silent switch /S")
    ck("Check: Not IsOBSInstalled" in s, "skip OBS when already installed")
    ck("waituntilterminated" in s and "runascurrentuser" in s,
       "child installer inherits elevated token")
    ck("VBCABLE" not in s.upper(), "VB-CABLE not embedded in installer")

    f = read(FETCH) if os.path.isfile(FETCH) else ""
    ck(SHA in f, "official OBS SHA-256 pinned in fetch script")
    ck("cdn-fastly.obsproject.com" in f, "official OBS CDN used")
    ck("installer/deps" in read(os.path.join(ROOT, ".gitignore")),
       "large third-party binary ignored by git")

    if os.path.isfile(DEPS):
        h = hashlib.sha256()
        with open(DEPS, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        ck(h.hexdigest() == SHA, "downloaded OBS installer matches official digest")
    else:
        print("  [SKIP] OBS binary not fetched yet (run installer/fetch_deps.py)")

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    ck(i18n.check_parity() == {"zh_only": [], "en_only": [],
                               "tts_zh_only": [], "tts_en_only": []},
       "i18n parity", i18n.check_parity())
    ck("vbc_hint" in i18n.ui_strings("en"), "English VB-CABLE hint exists")
    ck("VB-CABLE" in i18n.ui_strings("en")["vbc_hint"], "hint points to VB-CABLE")

    eula = read(os.path.join(ROOT, "installer", "EULA.txt"))
    ck("Third-party components" in eula and "第三方组件说明" in eula,
       "EULA carries bilingual third-party notice")
    ck("VB-CABLE is NOT bundled" in eula, "EULA states VB-CABLE is not bundled")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
