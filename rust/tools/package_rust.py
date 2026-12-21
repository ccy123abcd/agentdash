#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AgentDash 电脑端 Rust 正式版独立包。

r0.24 起包内自带 runtime/python + zoomcam.py + AgentDash.apk + 官方 OBS/VB-CABLE
依赖（首启按需静默安装），新机器不再依赖开发机上的 Python 残留；仍然绝不带
任何 token / 本机配置（apps.json 模板为空对象，隐私扫描命中就不出包）。

用法：
  runtime/python/python.exe rust/tools/package_rust.py
  runtime/python/python.exe rust/tools/package_rust.py --allow-untagged --output <临时zip>
"""
import argparse
import fnmatch
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")

# r0.24：干净环境依赖。复制时和 Python 正式包同一套排除口径，
# 绝把 __pycache__ / .pyc（嵌着开发机绝对路径）/ 运行态配置带进交付件。
IGNORE_PATTERNS = (
    "__pycache__", "*.pyc", "*.pyo", "*.log", "*.npy", "*.pid",
    "apps.json", "apps.json*", "ui-preview.html", "test_launch.py",
    "selftest.py", "make_readme.py", "license_state.json*",
    "device_id.json*", "*.tmp", "*.key", "*.pem", "*.bak",
    "voucher_payload.json", "voucher_codes.txt", ".port",
)

# 与 installer/fetch_deps.py 的固定哈希一致；不对就拒绝出包。
EXPECTED_DEPS = {
    "OBS-Studio-33.0.3-Windows-x64-Installer.exe":
        ("700be33c01468c2a1e43820bbcc49ba914f570f0f82250022bb680fba43b2a67", 193809816),
    "VBCABLE_Driver_Pack46.zip":
        ("bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90", 1324680),
}

# r0.24：首启依赖安装。CRLF + 纯 ASCII + 单行 PowerShell，不用 ^ 折行。
# 用 [char]34 拼引号，避免在 cmd 的双引号参数里再嵌双引号。
INSTALL_DEPS_BAT = r"""@echo off
chcp 65001 >nul
setlocal
set ROOT=%~dp0
echo Checking AgentDash dependencies (UAC may appear on first run)...

powershell -NoProfile -ExecutionPolicy Bypass -Command "$has = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like 'OBS Studio*' }; if (-not $has) { $exe=Join-Path $env:ROOT 'deps\OBS-Studio-33.0.3-Windows-x64-Installer.exe'; if (Test-Path $exe) { Write-Host 'Installing OBS Studio...'; Start-Process -FilePath $exe -ArgumentList '/S' -Verb RunAs -Wait } }"
if errorlevel 1 echo OBS install failed; continuing.

powershell -NoProfile -ExecutionPolicy Bypass -Command "$has = Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e96c-e325-11ce-bfc1-08002be10318}' -ErrorAction SilentlyContinue | ForEach-Object { (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).DriverDesc } | Where-Object { $_ -match 'CABLE|VB-Audio' }; if (-not $has) { $py=Join-Path $env:ROOT 'runtime\python\python.exe'; $zc=Join-Path $env:ROOT 'dashboard\install_vbcable.py'; $zip=Join-Path $env:ROOT 'deps\VBCABLE_Driver_Pack46.zip'; if ((Test-Path $py) -and (Test-Path $zc) -and (Test-Path $zip)) { $q=[char]34; $arg=$q+$zc+$q+' '+$q+$zip+$q; Write-Host 'Installing VB-CABLE...'; Start-Process -FilePath $py -ArgumentList $arg -Verb RunAs -Wait } }"
if errorlevel 1 echo VB-CABLE install failed; continuing.

echo Dependency check done.
endlocal
"""

# r0.24：Rust 页面渲染桥。token 走 stdin，绝不进命令行 / 日志。
RENDER_PAGE_PY = '''# -*- coding: utf-8 -*-
"""Render AgentDash setup/desktop/homescreen pages from the bundled Python templates."""
import json
import os
import sys

# r0.33：Windows 下 stdout 默认 ANSI(GBK)，Rust 按 UTF-8 读回会变菱形问号。
# 这里再把输出流强制成 UTF-8（双保险，Rust 侧也设了 PYTHONIOENCODING）。
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

req = json.loads(sys.stdin.read())
page = req.get("page") or "desktop"
lang = req.get("lang") or "zh"
token = req.get("token") or ""
port = int(req.get("port") or 18865)
host = req.get("host") or ""
ips = req.get("ips") or []

if page == "setup":
    import setup_page
    pairs = []
    for i, ip in enumerate(ips):
        pairs.append(["USB" if i == 0 else "WiFi", ip])
    html = setup_page.render(lang, ips=pairs, token=token, port=port)
elif page == "desktop":
    import desktop_page
    addr = ""
    if ips:
        addr = "http://%s:%d/" % (ips[0], port)
        if token:
            addr += "?k=" + token
    html = desktop_page.render(lang, token, host, addr)
elif page == "homescreen":
    import homescreen_page
    html = homescreen_page.render(lang, bool(token))
else:
    html = ""

sys.stdout.write(html)
'''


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


# r0.30：无窗口启动器。快捷方式 / 开机自启指向这个 .vbs，
# 由 WScript.Shell.Run(..., 0, False) 以隐藏窗口运行 start-rust-test.bat，
# 解决用户每次启动都弹出黑色命令行窗口的问题。纯 ASCII + CRLF。
LAUNCH_VBS = '''\' AgentDash Rust r0.30 - launch without a console window.
Option Explicit
Dim sh, fso, root, bat, q
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
q = Chr(34)
root = fso.GetParentFolderName(WScript.ScriptFullName)
bat = root & "\\start-rust-test.bat"
If fso.FileExists(bat) Then
  sh.Run q & bat & q & " hidden", 0, False
Else
  bat = root & "\\" & Chr(&H542F) & Chr(&H52A8) & "AgentDash.bat"
  If fso.FileExists(bat) Then sh.Run q & bat & q & " hidden", 0, False
End If
'''


def copy_tree(stage, src_rel, dst_rel):
    """复制运行目录，但按 IGNORE_PATTERNS 排除缓存/日志/本机配置。"""
    src = os.path.join(ROOT, src_rel)
    if not os.path.isdir(src):
        raise SystemExit("missing source dir: " + src_rel)
    dst = os.path.join(stage, dst_rel)
    os.makedirs(dst, exist_ok=True)
    for dirpath, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in IGNORE_PATTERNS]
        rel = os.path.relpath(dirpath, src)
        out_dir = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(out_dir, exist_ok=True)
        for name in files:
            if any(fnmatch.fnmatch(name, pat) for pat in IGNORE_PATTERNS):
                continue
            shutil.copy2(os.path.join(dirpath, name), os.path.join(out_dir, name))


def verify_dep(name):
    sha, size = EXPECTED_DEPS[name]
    path = os.path.join(ROOT, "installer", "deps", name)
    if not os.path.isfile(path) or os.path.getsize(path) != size:
        raise SystemExit("dependency missing or size mismatch: " + name)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    if h.hexdigest() != sha:
        raise SystemExit("dependency sha256 mismatch: " + name)
    return path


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
    # r0.24：三个说明页继续复用 Python 模板，Rust 只负责传参。
    for name in ("setup_page.py", "desktop_page.py", "homescreen_page.py",
                 "i18n.py", "update_check.py"):
        copy_one(root, "dashboard/" + name, "dashboard/" + name)
    copy_tree(root, "dashboard/_vendor", "dashboard/_vendor")
    write_text(os.path.join(root, "dashboard", "render_page.py"), RENDER_PAGE_PY)
    copy_one(root, "server/assets/tray.ico", "server/assets/tray.ico")

    # r0.16：USB 网络共享自动开启需要 adb（独立包不再依赖 Python 仓库的 platform-tools）。
    # 只带 adb 必需的 3 个二进制 + 官方 NOTICE，不带 fastboot 等无关工具。
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt"):
        copy_one(root, "platform-tools/" + name, "platform-tools/" + name)

    # r0.24：干净环境依赖。Python 只用来喂虚拟摄像头/装虚拟声卡，
    # Rust 本体不依赖 Python；这些文件让新机器不再需要开发机残留。
    copy_tree(root, "runtime/python", "runtime/python")
    copy_one(root, "zoomcam/zoomcam.py", "zoomcam/zoomcam.py")
    copy_one(root, "dashboard/install_vbcable.py", "dashboard/install_vbcable.py")
    copy_one(root, "tools/audio_route.py", "tools/audio_route.py")
    # r0.42：安装/更新时补端口放行规则（TCP 18865/8868/8869 + UDP 8866）。
    copy_one(root, "tools/ensure_firewall.ps1", "tools/ensure_firewall.ps1")
    copy_one(root, "apk/AndroidManifest.xml", "apk/AndroidManifest.xml")
    copy_one(root, "apk/dist/agent-dash.apk", "apk/dist/agent-dash.apk")
    for name in EXPECTED_DEPS:
        verify_dep(name)
        copy_one(root, "installer/deps/" + name, "deps/" + name)

    write_bat(os.path.join(root, "rust", "tools", "install_deps.bat"),
              INSTALL_DEPS_BAT)

    for name in ("fix_port_reserve_rust.bat", "switch_to_rust.bat", "switch_to_python.bat",
                 "cleanup_old.bat", "make_shortcuts.bat"):
        copy_one(root, "rust/tools/" + name, "rust/tools/" + name)

    launch = """@echo off
chcp 65001 >nul
rem r0.45: 双击 bat 时转给无窗口启动器，避免留在桌面/安装目录的黑色命令行窗口。
rem 只有 start-hidden.vbs 传来的 "hidden" 参数才真正跑本脚本；其余入口一律转发。
if /i "%~1"=="hidden" goto :agentdash_main
if exist "%~dp0start-hidden.vbs" (
  start "" wscript.exe "%~dp0start-hidden.vbs"
  exit /b 0
)
:agentdash_main
cd /d "%~dp0"
for /f "usebackq delims=" %%v in ("%~dp0VERSION") do set VER=%%v
title AgentDash Rust %VER%

echo ============================================
echo   AgentDash %VER%
echo   HTTP 18865 / cam 8868 / mic 8869
echo ============================================
echo.
set AGENTDASH_RUST_TRAY=1
set AGENTDASH_RUST_PORT=18865
set AGENTDASH_RUST_BRIDGE=1
set AGENTDASH_RUST_CAM_PORT=8868
set AGENTDASH_RUST_MIC_PORT=8869
echo Cleaning up any old AgentDash process (Rust + legacy Python, ports 18865/8866/8868/8869)...
if exist "%~dp0rust\\tools\\cleanup_old.bat" call "%~dp0rust\\tools\\cleanup_old.bat"
if exist "%~dp0rust\\tools\\install_deps.bat" call "%~dp0rust\\tools\\install_deps.bat"
if exist "%~dp0rust\\tools\\make_shortcuts.bat" call "%~dp0rust\\tools\\make_shortcuts.bat"
set AGENTDASH_PYTHON=%~dp0runtime\\python\\python.exe
set AGENTDASH_ZOOMCAM=%~dp0zoomcam\\zoomcam.py
echo First run generates a fresh token in dashboard\\apps.json.
echo Pair from phone: tray -^> allow pairing (2 min) -^> confirm on PC.
echo AgentDash is running. You can close this window: the service keeps running.
echo AgentDash 已启动；直接关掉本窗口不影响使用，停止服务请在托盘右键 -^> 退出。
echo.

start "" "http://127.0.0.1:18865"
"%~dp0agentdash-rust.exe"

echo.
echo Rust service stopped.
rem r0.30: restore original default playback device (VB-CABLE must not own it on exit).
"%~dp0agentdash-rust.exe" --restore-audio >nul 2>&1
if /i not "%~1"=="hidden" pause
"""
    write_bat(os.path.join(root, "启动AgentDash.bat"), launch)
    # ASCII-named copy for shortcuts / HKCU Run / tests (same content, %~dp0 resolves here).
    write_bat(os.path.join(root, "start-rust-test.bat"), launch)
    # r0.30：无窗口启动器（快捷方式 / 自启 / 更新器都指这个；bat 仍保留供排查）。
    write_bat(os.path.join(root, "start-hidden.vbs"), LAUNCH_VBS)
    write_bat(os.path.join(root, "启动AgentDash.vbs"), LAUNCH_VBS)
    return root


def privacy_scan(out):
    # r0.24：改扫最终 zip。scan_private 对散文件只拿 basename，认不出
    # runtime/python/ 这类目录白名单，会把官方 Python 二进制里的构建机路径误报；
    # 扫 zip 时条目名带完整相对路径，口径和 Python 正式包一致。
    cmd = [sys.executable, os.path.join(ROOT, "tools", "scan_private.py"), out]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.stdout.strip():
        sys.stdout.write(r.stdout)
    if r.stderr.strip():
        sys.stderr.write(r.stderr)
    if r.returncode != 0:
        try:
            os.remove(out)
        except OSError:
            pass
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
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for dirpath, _, names in os.walk(root):
                for n in sorted(names):
                    p = os.path.join(dirpath, n)
                    z.write(p, os.path.relpath(p, stage).replace("\\", "/"))
    privacy_scan(out)
    print("PACKAGE=%s" % out)
    print("VERSION=%s" % version)
    print("ENTRIES=%d" % len(zipfile.ZipFile(out).namelist()))


if __name__ == "__main__":
    main()
