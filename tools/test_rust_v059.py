#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.59 闸门：启动页 Dock 一键开关按钮。

验证：
  1) 版本 r0.59 / versionCode 178，文档已记 r0.59；
  2) index.html 启动页 Dock 按钮静态契约：#launchDockBtn、appOnly、
     renderLaunchDockBtn / wireLaunchDock、saveCfg({dock_enabled})、与设置页同步；
  3) i18n 中英 +2 键（launch_dock_on / launch_dock_off）、check_parity 四项空、
     rust/assets/ui_zh.json / ui_en.json 含新键且键数 660；
  4) 若 r0.59 zip 已打，复核包内 VERSION / 前端 / 隐私扫描零命中。
"""
import json
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.59.zip")
PY = os.path.join(ROOT, "runtime", "python", "python.exe")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    print("== r0.59 launch page Dock toggle ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("VERSION=r0.59", ver == "r0.59", ver)
    check("rust/VERSION=r0.59", rver == "r0.59", rver)
    check("manifest versionCode=178 / versionName=r0.59",
          'android:versionCode="178"' in man and 'android:versionName="r0.59"' in man)
    check("CHANGELOG 已记 r0.59", "## r0.59" in text(os.path.join(ROOT, "CHANGELOG.md")))
    check("rust/CHANGELOG 已记 r0.59", "## r0.59" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("rust/SPEC 已记 r0.59", "r0.59" in text(os.path.join(RUST, "SPEC.md")))
    check("README 进度表已记 r0.59", "| r0.59 |" in text(os.path.join(ROOT, "README.md")))
    check("RELEASE 规范记录已记 r0.59", "r0.59" in text(os.path.join(ROOT, "RELEASE.md")))

    html = text(os.path.join(DASH, "index.html"))
    check("启动页含 #launchDockBtn", 'id="launchDockBtn"' in html)
    check("按钮仅桌面 APP 显示", 'class="sbtn appOnly" id="launchDockBtn"' in html
          and 'html[data-app="1"] #launchEditBtn,html[data-app="1"] #launchDockBtn' in html)
    check("按钮高亮样式", "#launchDockBtn.on{" in html)
    check("renderLaunchDockBtn 文案切换",
          "function renderLaunchDockBtn()" in html
          and "T(on ? 'launch_dock_off' : 'launch_dock_on')" in html)
    check("wireLaunchDock 写 saveCfg",
          "function wireLaunchDock()" in html and "saveCfg({dock_enabled:" in html)
    check("初始化调用 wireLaunchDock", "wireLaunchDock();" in html)
    check("设置页同步", "renderDesktopSettings();" in html and "renderLaunchDockBtn();" in html)
    check("按钮在启动页 ticker 内", html.find('id="tickMsg"') < html.find('id="launchDockBtn"') < html.find('id="launchEditBtn"'))

    # i18n parity + 资产表
    r = subprocess.run([PY, "-c",
        "import sys,json;sys.path.insert(0,'dashboard');import i18n;"
        "p=i18n.check_parity();assert all(not v for v in p.values()),p;"
        "zh=i18n.ui_strings('zh');en=i18n.ui_strings('en');"
        "assert zh['launch_dock_on']=='打开 Dock' and zh['launch_dock_off']=='关闭 Dock';"
        "assert en['launch_dock_on']=='Show Dock' and en['launch_dock_off']=='Hide Dock';"
        "print(len(zh),len(en))"],
        cwd=ROOT, capture_output=True, text=True)
    check("i18n parity 四项空 + 新键中英", r.returncode == 0 and "660 660" in r.stdout, r.stdout + r.stderr)
    for name in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", name), encoding="utf-8"))
        check("资产表 %s 含新键且 660 键" % name,
              "launch_dock_on" in d and "launch_dock_off" in d and len(d) == 660, str(len(d)))

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            check("zip 内 VERSION=r0.59",
                  z.read("AgentDash-Rust-r0.59/VERSION").decode("utf-8").strip() == "r0.59")
            html_in = z.read("AgentDash-Rust-r0.59/dashboard/index.html").decode("utf-8")
            check("zip 内前端含 launchDockBtn", 'id="launchDockBtn"' in html_in)
        sys_p = os.path.join(ROOT, "tools", "scan_private.py")
        if os.path.isfile(sys_p):
            rr = subprocess.run([PY, sys_p, ZIP], capture_output=True, text=True)
            check("zip 隐私扫描零命中", rr.returncode == 0, rr.stdout[-300:])
    else:
        print("INFO r0.59 zip 尚未打包（package_rust 后复核）")

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
