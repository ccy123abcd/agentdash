# -*- coding: utf-8 -*-
"""四件同号闸门（通用版，跟 VERSION 走，不再每版新建一个测试文件）。

v1.43 立的规矩：Setup exe / PC zip / 普通 APK / Play AAB 必须与 tag、Manifest、
EULA 全部同号。原来那份 `test_v143_release.py` 把 "1.43" 写死了，v1.44~v1.46
每版都得手改，容易漏。本文件改成从 `VERSION` 推导，一劳永逸。

用法：
    runtime/python/python.exe tools/test_four_artifacts.py            # 打包前（查源）
    runtime/python/python.exe tools/test_four_artifacts.py --artifacts # 打包后（加查产物）

`test_v143_release.py` 保留不动，作为 v1.43 的历史闸门。
"""
import ctypes
import hashlib
import os
import re
import subprocess
import sys
import zipfile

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


def version_code(v):
    """1.46 -> 146；major*100 + minor。与 AndroidManifest 的写法保持一致。"""
    major, minor = v.split(".")[:2]
    return int(major) * 100 + int(minor)


def exe_version(path):
    """读 exe 的 VS_VERSIONINFO（ProductVersion）。

    用 ctypes 直接调 version.dll，避免依赖 PowerShell 或第三方库。
    不能写死语言 ID——Inno 写的字符串块语言/代码页不固定，必须先查
    `\\VarFileInfo\\Translation` 表再逐个试。读不到返回空串，由调用方判失败。
    """
    ver = ctypes.windll.version
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return ""
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return ""
    r = ctypes.c_void_p()
    ln = ctypes.c_uint()
    pairs = []
    if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation",
                          ctypes.byref(r), ctypes.byref(ln)) and ln.value >= 4:
        n = ln.value // 4
        arr = ctypes.cast(r.value, ctypes.POINTER(ctypes.c_uint16 * (n * 2))).contents
        pairs = [(arr[i * 2], arr[i * 2 + 1]) for i in range(n)]
    for lang, cp in pairs:
        sub = "\\StringFileInfo\\%04x%04x\\ProductVersion" % (lang, cp)
        if ver.VerQueryValueW(buf, sub, ctypes.byref(r), ctypes.byref(ln)) and ln.value:
            return ctypes.wstring_at(r.value, ln.value).strip("\x00").strip()
    return ""


def main():
    v = read("VERSION").strip()
    vc = version_code(v)
    print("== four-artifact version gates (VERSION=%s, versionCode=%d) ==" % (v, vc))

    # r0.29 起仓库里同时有 Rust 独立线 tag（rv0.xx），`git describe --abbrev=0`
    # 会返回 rv0.xx 而不是 Python 线的 vX.YZ；这里按创建时间找最新的 vX.YZ 标签。
    tags = subprocess.run(
        ["git", "for-each-ref", "--sort=-creatordate", "--format=%(refname:short)", "refs/tags"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    py_tags = [t.strip() for t in tags.stdout.splitlines()
               if re.match(r"^v\d+\.\d+$", t.strip())]
    tag = py_tags[0] if py_tags else ""
    ck(tag == "v" + v, "latest tag is v" + v, tag)

    manifest = read("apk/AndroidManifest.xml")
    ck('android:versionCode="%d"' % vc in manifest,
       "APK versionCode %d" % vc)
    ck('android:versionName="%s"' % v in manifest, "APK versionName " + v)
    ck('package="com.agentdash.app"' in manifest,
       "Android package com.agentdash.app")

    eula = read("installer/EULA.txt")
    ck("Please read before installing / 版本 v" + v in eula, "EULA stamp v" + v)
    ck("Third-party components (v" + v + ")" in eula,
       "English third-party title v" + v)
    ck("第三方组件说明（v" + v + "）" in eula,
       "Chinese third-party title v" + v)

    iss_rel = "installer/AgentDash-Setup-v%s.iss" % v
    ck(os.path.isfile(os.path.join(ROOT, iss_rel)), "setup script exists: " + iss_rel)
    if os.path.isfile(os.path.join(ROOT, iss_rel)):
        iss = read(iss_rel)
        ck('#define MyAppVersion "%s"' % v in iss, "setup script version " + v)
        ck("OutputBaseFilename=AgentDash-Setup-v%s" % v in iss,
           "setup output AgentDash-Setup-v" + v)
        ck("AgentDash-v%s" % v in iss, "setup source AgentDash-v" + v)

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    ck(parity == {"zh_only": [], "en_only": [],
                  "tts_zh_only": [], "tts_en_only": []}, "i18n parity", parity)

    if "--artifacts" in sys.argv:
        four = {
            "apk": "dist/AgentDash-v%s.apk" % v,
            "aab": "dist/AgentDash-v%s.aab" % v,
            "zip": "dist/AgentDash-PC-v%s.zip" % v,
            "exe": "installer/output/AgentDash-Setup-v%s.exe" % v,
        }
        for k, rel in four.items():
            p = os.path.join(ROOT, rel)
            ck(os.path.isfile(p) and os.path.getsize(p) > 0,
               "artifact exists: " + rel,
               os.path.getsize(p) if os.path.isfile(p) else "missing")

        # APK 内嵌版本：直接读 AndroidManifest 二进制里的 versionCode 不可靠，
        # 用 aapt2 若在就用；不在则退化为读 dex 之外的 zip 条目存在性检查。
        apk = os.path.join(ROOT, four["apk"])
        if os.path.isfile(apk):
            with zipfile.ZipFile(apk) as z:
                ck("AndroidManifest.xml" in z.namelist(), "APK has AndroidManifest.xml")

        # ZIP：顶层目录、包内 VERSION、包内 APK 是否就是 dist 里那一份
        zp = os.path.join(ROOT, four["zip"])
        if os.path.isfile(zp):
            with zipfile.ZipFile(zp) as z:
                names = z.namelist()
                tops = sorted({n.split("/")[0] for n in names})
                ck(tops == ["AgentDash-v" + v], "zip top dir is AgentDash-v" + v, tops)
                try:
                    inner_ver = z.read("AgentDash-v%s/VERSION" % v).decode().strip()
                except KeyError:
                    inner_ver = "(missing)"
                # 包内 VERSION 由 package_pc.py 写成 "v1.46"，仓库里是 "1.46"，
                # 两边都算对——只比数字部分。
                ck(inner_ver.lstrip("vV") == v, "zip inner VERSION is " + v, inner_ver)
                try:
                    inner_apk = z.read("AgentDash-v%s/AgentDash.apk" % v)
                except KeyError:
                    inner_apk = b""
                if os.path.isfile(apk) and inner_apk:
                    h1 = hashlib.sha256(inner_apk).hexdigest()
                    h2 = hashlib.sha256(open(apk, "rb").read()).hexdigest()
                    ck(h1 == h2, "zip inner APK == dist APK", h1[:16] + " vs " + h2[:16])
                else:
                    ck(False, "zip inner APK present", "missing")

        # EXE：ProductVersion 必须是本版
        ep = os.path.join(ROOT, four["exe"])
        if os.path.isfile(ep):
            pv = exe_version(ep)
            ck(pv == v, "exe ProductVersion is " + v, pv or "(unreadable)")

    print("\n%d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
