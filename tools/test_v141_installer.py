# -*- coding: utf-8 -*-
"""v1.41: static gates for the fully merged Setup exe.

v1.40 installed OBS silently and left VB-CABLE to the user.  v1.41 bundles the
official VB-CABLE driver pack AS IS and clicks its dialog via a helper script.
This script is static only; a clean Windows VM is still required for acceptance.
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISS = os.path.join(ROOT, "installer", "AgentDash-Setup-v1.41.iss")
FETCH = os.path.join(ROOT, "installer", "fetch_deps.py")
HELPER = os.path.join(ROOT, "dashboard", "install_vbcable.py")
DEPS = os.path.join(ROOT, "installer", "deps")
OBS_SHA = "700be33c01468c2a1e43820bbcc49ba914f570f0f82250022bb680fba43b2a67"
VBC_SHA = "bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90"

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


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    print("== v1.41 merged installer static checks ==")
    ck(os.path.isfile(ISS), "v1.41 .iss exists")
    if not os.path.isfile(ISS):
        return 1
    s = read(ISS)
    ck("PrivilegesRequired=admin" in s, "single elevated prompt")
    ck("OBS-Studio-33.0.3-Windows-x64-Installer.exe" in s, "pinned OBS installer")
    ck('Parameters: "/S"' in s, "OBS NSIS silent switch /S")
    ck("Check: Not IsOBSInstalled" in s, "skip OBS when present")
    ck("VBCABLE_Driver_Pack46.zip" in s, "official VB-CABLE pack bundled")
    ck("install_vbcable.py" in s, "VB-CABLE silent helper wired")
    ck("waituntilterminated" in s and "runascurrentuser" in s,
       "child installers inherit elevated token")

    f = read(FETCH) if os.path.isfile(FETCH) else ""
    ck(OBS_SHA in f and VBC_SHA in f, "both official SHA-256 digests pinned")
    ck("download.vb-audio.com" in f and "cdn-fastly.obsproject.com" in f,
       "official download hosts only")

    ck(os.path.isfile(HELPER), "VB-CABLE helper exists")
    if os.path.isfile(HELPER):
        h = read(HELPER)
        ck("BM_CLICK" in h and "INSTALL DRIVER" in h.upper(),
           "helper hides dialog and clicks Install Driver")
        ck("already_installed" in h, "helper skips when VB-CABLE already present")

    for name, sha in (("OBS-Studio-33.0.3-Windows-x64-Installer.exe", OBS_SHA),
                      ("VBCABLE_Driver_Pack46.zip", VBC_SHA)):
        p = os.path.join(DEPS, name)
        if os.path.isfile(p):
            ck(digest(p) == sha, "downloaded %s matches official digest" % name)
        else:
            print("  [SKIP] %s not fetched yet" % name)

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    ck(parity == {"zh_only": [], "en_only": [],
                  "tts_zh_only": [], "tts_en_only": []}, "i18n parity", parity)
    ck("installed silently by Setup" in i18n.ui_strings("en")["vbc_hint"],
       "English hint reflects bundled VB-CABLE")

    eula = read(os.path.join(ROOT, "installer", "EULA.txt"))
    ck("Third-party components (v1.41)" in eula and "第三方组件说明（v1.41）" in eula,
       "bilingual third-party notice at v1.41")
    ck("VB-CABLE is donationware" in eula and "www.vb-cable.com" in eula,
       "VB-CABLE attribution present")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
