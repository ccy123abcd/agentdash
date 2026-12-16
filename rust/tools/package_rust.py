#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rust 验证版独立包：只打 Rust 需要的文件，绝不带 Python token/运行时。

用法：
  runtime/python/python.exe rust/tools/package_rust.py
  runtime/python/python.exe rust/tools/package_rust.py --allow-untagged --output <临时zip>
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")


def read_version():
    with open(os.path.join(RUST, "VERSION"), encoding="utf-8") as f:
        return f.read().strip()


def check_tag(version, allow_untagged):
    expected = "rv" + version[1:]  # r0.08 -> rv0.08
    try:
        got = subprocess.check_output(
            ["git", "-C", ROOT, "describe", "--tags", "--abbrev=0"],
            text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        got = ""
    if got == expected:
        return True, got
    if allow_untagged:
        return True, got or "(untagged)"
    raise SystemExit("tag mismatch: expect %s, got %s (use --allow-untagged only for gates)" % (expected, got))


def copy_one(stage, src_rel, dst_rel):
    src = os.path.join(ROOT, src_rel)
    if not os.path.isfile(src):
        raise SystemExit("missing source file: " + src_rel)
    dst = os.path.join(stage, dst_rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_bat(path, text):
    """Windows bat 必须 CRLF + 纯 ASCII 注释；LF 会让 cmd 把 rem/taskkill 行解析乱。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


def build_stage(stage, version):
    base = "AgentDash-Rust-" + version
    root = os.path.join(stage, base)

    copy_one(root, "rust/target/release/agentdash-rust.exe", "agentdash-rust.exe")
    copy_one(root, "rust/VERSION", "VERSION")
    for name in ("CHANGELOG.md", "SPEC.md", "BENCHMARK.md", "HERMES-RISK.md"):
        copy_one(root, "rust/" + name, "docs/" + name)

    for name in ("ui_zh.json", "ui_en.json", "tts_zh.json", "tts_en.json"):
        copy_one(root, "rust/assets/" + name, "assets/" + name)

    # 前端一字不改，只带静态资源和图标；apps.json 用空模板，token 首启生成。
    for name in ("index.html", "cam.html", "keys.html", "manifest.json",
                 "qr_zh.png", "qr_en.png", "agent.ico"):
        copy_one(root, "dashboard/" + name, "dashboard/" + name)
    for name in ("app-192.png", "app-512.png", "hermes.png", "obs.png",
                 "youtube.png", "reddit.png", "wechat.png", "zoom.png"):
        copy_one(root, "dashboard/icons/" + name, "dashboard/icons/" + name)
    write_text(os.path.join(root, "dashboard", "apps.json"), "{}\n")
    # r0.10：兑换码清单只有 hash + 签名 + 公钥，没有明文码；可随包分发。
    for name in ("voucher_manifest.json", "voucher_pubkey.json"):
        copy_one(root, "dashboard/" + name, "dashboard/" + name)
    copy_one(root, "server/assets/tray.ico", "server/assets/tray.ico")

    # r0.16：USB 网络共享自动开启需要 adb（独立包不再依赖 Python 仓库的 platform-tools）。
    # 只带 adb 必需的 3 个二进制 + 官方 NOTICE，不带 fastboot 等无关工具。
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt"):
        copy_one(root, "platform-tools/" + name, "platform-tools/" + name)

    for name in ("fix_port_reserve_rust.bat", "switch_to_rust.bat", "switch_to_python.bat",
                 "cleanup_old.bat"):
        copy_one(root, "rust/tools/" + name, "rust/tools/" + name)

    launch = """@echo off
chcp 65001 >nul
cd /d "%~dp0"
for /f "usebackq delims=" %%v in ("%~dp0VERSION") do set VER=%%v
title AgentDash Rust %VER%

echo ============================================
echo   AgentDash Rust %VER% (standalone package)
echo   HTTP 18865 / cam 18868 / mic 18869
echo   Python production 8865 is NOT touched.
echo ============================================
echo.
set AGENTDASH_RUST_TRAY=1
echo Cleaning up any old AgentDash Rust process (ports 18865/8866/8868/8869)...
if exist "%~dp0rust\\tools\\cleanup_old.bat" call "%~dp0rust\\tools\\cleanup_old.bat"
rem Optional virtual camera: point these two vars at a Python runtime + zoomcam.py
rem to reuse the existing Python virtual-camera feeder (package carries neither).
echo First run generates a fresh token in dashboard\\apps.json.
echo Pair from phone: tray -^> allow pairing (2 min) -^> confirm on PC.
echo Close this window to stop the Rust validation server.
echo.

start "" "http://127.0.0.1:18865"
"%~dp0agentdash-rust.exe"

echo.
echo Rust service stopped.
pause
"""
    write_bat(os.path.join(root, "启动Rust验证版.bat"), launch)
    return root


def privacy_scan(root):
    files = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            files.append(os.path.join(dirpath, n))
    cmd = [sys.executable, os.path.join(ROOT, "tools", "scan_private.py")] + files
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        raise SystemExit("privacy scan failed; package not written")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="")
    ap.add_argument("--allow-untagged", action="store_true")
    args = ap.parse_args()

    version = read_version()
    check_tag(version, args.allow_untagged)
    if not os.path.isfile(EXE):
        raise SystemExit("exe missing: " + EXE + " (run cargo build --release first)")

    out = args.output or os.path.join(RUST, "dist", "AgentDash-Rust-" + version + ".zip")
    out = os.path.abspath(out)
    if os.path.exists(out) and not args.output:
        raise SystemExit("output exists, choose another --output path: " + out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="agentdash-rust-pkg-") as stage:
        root = build_stage(stage, version)
        apps = os.path.join(root, "dashboard", "apps.json")
        if open(apps, encoding="utf-8").read().strip() != "{}":
            raise SystemExit("apps.json template must be empty (no token in package)")
        privacy_scan(root)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for dirpath, _, names in os.walk(root):
                for n in sorted(names):
                    p = os.path.join(dirpath, n)
                    z.write(p, os.path.relpath(p, stage).replace("\\", "/"))
    print("PACKAGE=%s" % out)
    print("VERSION=%s" % version)
    print("ENTRIES=%d" % len(zipfile.ZipFile(out).namelist()))


if __name__ == "__main__":
    main()
