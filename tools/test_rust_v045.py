#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.45 闸门：双击 bat 自隐藏 + 安装器强制显示目录选择页。

用户真机反馈（2026-12-21）：
  ① 启动弹黑色命令行窗口（之前 r0.30 修过又复发）。截图为 启动AgentDash.bat
     控制台窗口，说明有人双击了留在安装目录的 bat（快捷方式/Setup/自启都指向
     start-hidden.vbs，本身无窗口）。
  ② 安装包默认装 C 盘、不给选。根因 Inno 的 DisableDirPage 默认 auto，检测到
     之前装过就跳过「选择安装位置」页。

验证：
  1) VERSION >= r0.45（后续版本不应让历史闸门假失败）；CHANGELOG/SPEC 已记；
  2) package_rust.py：launch 模板开头有 hidden 参数判定 + 转发 start-hidden.vbs
     + exit /b 0；原末尾 pause 仍在（仅 hidden 分支跳过）；
  3) build_setup.py：ISS 模板含 DisableDirPage=no，且不含 UsePreviousAppDir=no；
  4) 生成 r0.45 的 ISS 确认 DisableDirPage=no 且 DefaultDirName 未写死为纯 C;
  5) cargo test 全量串行；
  6) 隐私扫描零命中；
  7) 若 r0.45 zip 已打包：包内两个 bat 首行含自隐藏逻辑、vbs 仍是无窗口启动。
"""
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
PKG = os.path.join(RUST, "tools", "package_rust.py")
SETUP = os.path.join(RUST, "tools", "build_setup.py")
ISS = os.path.join(ROOT, "installer", "AgentDash-Rust-Setup-r0.45.iss")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.45.zip")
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
    global OK, FAIL
    print("== r0.45 no-console bat + installer directory page ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.45", digits.isdigit() and int(digits) >= 45, rv)
    check("CHANGELOG 已记 r0.45", "## r0.45" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.45", "### r0.45" in text(os.path.join(RUST, "SPEC.md")))

    pkg = text(PKG)
    check("launch bat 有 hidden 参数判定",
          'if /i "%~1"=="hidden" goto :agentdash_main' in pkg)
    check("非 hidden 入口转发 start-hidden.vbs 并退出",
          'start "" wscript.exe "%~dp0start-hidden.vbs"' in pkg and "exit /b 0" in pkg)
    check("自隐藏逻辑在 title 之前",
          pkg.find('"%~1"=="hidden" goto :agentdash_main') < pkg.find("title AgentDash Rust"))
    check("原末尾 pause 条件保留（仅 hidden 分支跳过）",
          'if /i not "%~1"=="hidden" pause' in pkg)
    check("vbs 仍是无窗口启动（sh.Run ..., 0, False）",
          'sh.Run q & bat & q & " hidden", 0, False' in pkg)

    setup = text(SETUP)
    check("ISS 模板强制显示目录选择页", "DisableDirPage=no" in setup)
    check("未误加 UsePreviousAppDir=no（升级会丢上次目录）", "UsePreviousAppDir=no" not in setup)
    check("就地更新仍走 {app} 变量", 'DestDir: "{app}"' in setup and '"{app}\\start-hidden.vbs"' in setup)

    if os.path.isfile(ISS):
        iss = text(ISS)
        check("生成的 r0.45 ISS 含 DisableDirPage=no", "DisableDirPage=no" in iss)
        check("生成的 ISS DefaultDirName 仍是 localappdata 默认",
              "DefaultDirName={localappdata}\\AgentDashRust\\AgentDash-Rust" in iss)
    else:
        print("INFO r0.45 ISS 尚未生成（build_setup 后复核）")

    if "--skip-cargo-tests" not in sys.argv:
        r = subprocess.run(["cargo", "test", "--manifest-path",
                            os.path.join(RUST, "Cargo.toml"), "--", "--test-threads=1"],
                           cwd=ROOT, text=True, capture_output=True, timeout=600)
        m = re.search(r"test result: ok\. (\d+) passed", r.stdout)
        passed = int(m.group(1)) if m else 0
        check("cargo test >= 141 passed", r.returncode == 0 and passed >= 141,
              "rc=%s passed=%s" % (r.returncode, passed))

    # 隐私：真兑换码前缀 + 内网 IP（文档白名单占位除外）
    blob = "\n".join(text(p) for p in (PKG, SETUP,
                     os.path.join(RUST, "CHANGELOG.md"),
                     os.path.join(RUST, "SPEC.md")) if os.path.isfile(p))
    codes = [m.group(0) for m in re.finditer(r"AGENTDASH-[A-Z0-9]{4}-", blob) if "XXXX" not in m.group(0)]
    ips = [m.group(0) for m in re.finditer(r"\b10\.\d+\.\d+\.\d+\b|\b192\.168\.\d+\.\d+\b", blob)
           if m.group(0) != "192.168.1.1"]
    check("敏感扫描：无真兑换码", not codes, str(codes[:3]))
    check("敏感扫描：无内网 IP", not ips, str(ips[:3]))

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            ok = True
            for n in ("AgentDash-Rust-r0.45/启动AgentDash.bat",
                      "AgentDash-Rust-r0.45/start-rust-test.bat"):
                if n not in names:
                    ok = False
                    break
                body = z.read(n).decode("utf-8", "replace")
                if '"%~1"=="hidden" goto :agentdash_main' not in body:
                    ok = False
            check("zip 内两个 bat 都带自隐藏逻辑", ok)
            check("zip 内 vbs 未变（无窗口）",
                  "AgentDash-Rust-r0.45/start-hidden.vbs" in names and
                  "sh.Run" in z.read("AgentDash-Rust-r0.45/start-hidden.vbs").decode("utf-8", "replace"))
            ver = z.read("AgentDash-Rust-r0.45/VERSION").decode().strip()
            check("zip 内 VERSION=r0.45", ver == "r0.45", ver)
    else:
        print("INFO r0.45 zip 尚未打包（package_rust 后复核）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
