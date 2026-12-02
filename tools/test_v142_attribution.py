# -*- coding: utf-8 -*-
"""v1.42: keep VB-CABLE redistribution attribution non-negotiable.

Silent install is allowed only for the child installer window. The product must
still disclose origin + donationware + donation opportunity in EULA and app.
v1.43: the version stamp now follows VERSION, so this gate stays valid when the
whole package is bumped to a single unified version.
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
    version = read("VERSION").strip()
    print("== VB-CABLE attribution gates (current %s) ==" % version)
    iss = read("installer/AgentDash-Setup-v%s.iss" % version)
    ck('#define MyAppVersion "%s"' % version in iss,
       "installer script exists for current version")
    ck("AgentDash-v%s" % version in iss and "AgentDash-Setup-v%s" % version in iss,
       "staged folder and output name follow current version")

    eula = read("installer/EULA.txt")
    ck("Third-party components (v%s)" % version in eula,
       "English EULA title follows current version")
    ck("第三方组件说明（v%s）" % version in eula,
       "Chinese EULA title follows current version")
    ck("www.vb-cable.com" in eula, "VB-CABLE origin in EULA")
    ck("VB-CABLE is donationware" in eula, "donationware in EULA")
    ck("All participations are welcome" in eula, "donation invitation in English EULA")
    ck("欢迎捐助支持" in eula, "donation invitation in Chinese EULA")

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    ck(parity == {"zh_only": [], "en_only": [],
                  "tts_zh_only": [], "tts_en_only": []}, "i18n parity", parity)
    zh = i18n.ui_strings("zh")["vbc_hint"]
    en = i18n.ui_strings("en")["vbc_hint"]
    ck("www.vb-cable.com" in zh and "donationware" in zh and "欢迎捐助" in zh,
       "Chinese in-app hint discloses origin + donationware", zh)
    ck("www.vb-cable.com" in en and "donationware" in en and "donations welcome" in en,
       "English in-app hint discloses origin + donationware", en)

    rel = read("RELEASE.md")
    ck("合规底线" in rel and "不允许静默到没有署名" in rel,
       "spec records silent-install attribution boundary")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
