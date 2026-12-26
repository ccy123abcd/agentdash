#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.58 闸门：就地更新抗文件占用（通用，非仅本机）。

验证：
  1) 版本 r0.58 / versionCode 177，文档已记 r0.58；
  2) updater.rs 安装脚本三道防线静态契约：
     - 覆盖前按 ExecutablePath 位于旧安装目录通用清理所有子进程（不靠进程名白名单）
     - 斜杠规范化（/ -> \\）+ OrdinalIgnoreCase + 最多 3 轮
     - 单文件 Copy-Item 失败只记 install-failed.log 不中断（无 throw）
     - 解压/遍历异常包进 try
     - 末尾无论如何兜底重启（start-hidden.vbs / 启动AgentDash.bat）
     - 保留 apps.json / license_state.json / window-keeper.json 等运行态文件
     - $ProgressPreference='SilentlyContinue'；install_json 无重复 script_bat
  3) 若 r0.58 zip 已打，复核包内 VERSION / 隐私扫描零命中。
"""
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.58.zip")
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
    print("== r0.58 in-place update resilience ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("VERSION=r0.58", ver == "r0.58", ver)
    check("rust/VERSION=r0.58", rver == "r0.58", rver)
    check("manifest versionCode=177 / versionName=r0.58",
          'android:versionCode="177"' in man and 'android:versionName="r0.58"' in man)
    check("CHANGELOG 已记 r0.58", "## r0.58" in text(os.path.join(ROOT, "CHANGELOG.md")))
    check("rust/CHANGELOG 已记 r0.58", "## r0.58" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("rust/SPEC 已记 r0.58", "r0.58" in text(os.path.join(RUST, "SPEC.md")))
    check("README 进度表已记 r0.58", "| r0.58 |" in text(os.path.join(ROOT, "README.md")))
    check("RELEASE 规范记录已记 r0.58", "r0.58" in text(os.path.join(ROOT, "RELEASE.md")))

    upd = text(os.path.join(RUST, "src", "updater.rs"))
    m = re.search(r'fn build_install_ps1\(.*?r#"(.*?)"#\s*\.replace', upd, re.S)
    ps = m.group(1) if m else ""
    check("build_install_ps1 模板可提取", bool(ps))
    check("按 ExecutablePath 通用清理子进程", "Get-CimInstance Win32_Process" in ps
          and "StartsWith($rootPrefix" in ps)
    check("斜杠规范化 + 忽略大小写", "Replace('/', '\\')" in ps
          and "[System.StringComparison]::OrdinalIgnoreCase" in ps)
    check("多轮清理覆盖父子进程链", "$round -lt 3" in ps)
    check("单文件失败只记日志不中断", "if (-not $copied) { $script:failed += $rel }" in ps
          and "install-failed.log" in ps)
    check("整体覆盖包进 try 兜底", "try {" in ps and "FATAL:" in ps
          and "$script:failed += ('FATAL: '" in ps)
    check("末尾兜底重启", "兜底重启" in ps and "start-hidden.vbs" in ps
          and "Start-Process" in ps)
    check("保留运行态文件", all(k in ps for k in (
        "'dashboard\\apps.json'", "'dashboard\\license_state.json'", "'window-keeper.json'")))
    check("解压不刷屏", "$ProgressPreference = 'SilentlyContinue'" in ps)
    check("install_json 无重复 script_bat", upd.count("let script_bat = format!(") == 1)
    check("r0.58 单测断言存在", "r0.58" in upd and "StartsWith($rootPrefix" in upd)

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            check("zip 内 VERSION=r0.58",
                  z.read("AgentDash-Rust-r0.58/VERSION").decode("utf-8").strip() == "r0.58")
            check("zip 内含新 updater 二进制",
                  "AgentDash-Rust-r0.58/agentdash-rust.exe" in names)
            sys = os.path.join(ROOT, "tools", "scan_private.py")
            if os.path.isfile(sys):
                import subprocess
                r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                                    sys, ZIP], capture_output=True, text=True)
                check("zip 隐私扫描零命中", r.returncode == 0, r.stdout[-300:])
    else:
        print("INFO r0.58 zip 尚未打包（package_rust 后复核）")

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
