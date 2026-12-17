#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.24 闸门：修「手机连到旧 Python 服务 → 麦克风图标显示停用/电脑没收到」。

根因（r0.23 现场）：
  - 旧 Python 的 tray/watchdog/server 仍在 HKCU Run 自启（值名改成
    AgentDashDisabledByRust 并不会停用它），登录后又占了 TCP 8865 + UDP 8866；
  - Rust 的 UDP 发现启动时 bind 失败就直接退出线程，不会重试；
  - 手机广播发现只收到 Python 回的 8865，于是打开的是旧看板，旧看板问的是
    旧 Python 的 /api/mic/status（false）→ 侧栏麦克风「停用」、卡片「电脑没收到」，
    而 Rust 的 8869 其实一直在收手机麦克风。

本闸门验证：
  1) discovery.rs 在端口被占用时循环重试，端口释放后能真正接管回包；
  2) cleanup_old.bat 会停旧 Python 进程并把旧自启值移出 Run（先备份）；
  3) package_rust.py 已带干净环境依赖与首启安装脚本（OBS/VB-CABLE 先查后装）；
  4) 页面桥 /setup /desktop /homescreen 接线存在。
不碰生产服务、不写真码；隔离端口 + 临时目录。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
DISCOVERY = os.path.join(RUST, "src", "discovery.rs")
CLEANUP = os.path.join(RUST, "tools", "cleanup_old.bat")
PACKAGE = os.path.join(RUST, "tools", "package_rust.py")
API = os.path.join(RUST, "src", "api.rs")
PAGES = os.path.join(RUST, "src", "pages.rs")
OK = FAIL = SKIP = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def skip(name, why):
    global SKIP
    SKIP += 1; print("SKIP", name, why)


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ask_discovery(port, timeout=0.35):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(b"AGENTDASH?", ("127.0.0.1", port))
        data, _ = s.recvfrom(1024)
        return data.decode("utf-8", "replace")
    except Exception:
        return ""
    finally:
        s.close()


def discovery_takeover_test():
    if not os.path.isfile(EXE):
        skip("UDP 发现占用重试实测", "release exe 不存在，先 cargo build --release")
        return
    blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    blocker.bind(("0.0.0.0", 0))
    dport = blocker.getsockname()[1]
    tport = free_tcp()
    with tempfile.TemporaryDirectory(prefix="agentdash-r024-") as td:
        dash = os.path.join(td, "dashboard")
        os.makedirs(dash)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write("ok")
        apps = os.path.join(dash, "apps.json")
        open(apps, "w", encoding="utf-8").write("{}\n")
        open(os.path.join(td, "VERSION"), "w", encoding="utf-8").write("r0.24\n")
        env = dict(os.environ)
        env.update({
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_CONFIG_PATH": apps,
            "AGENTDASH_RUST_PORT": str(tport),
            "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
            "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
            "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "update-state.json"),
        })
        for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
                  "AGENTDASH_RUST_INTENT"):
            env.pop(k, None)
        p = subprocess.Popen([EXE, "--server"], cwd=td, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            up = False
            for _ in range(80):
                try:
                    urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % tport, timeout=1)
                    up = True
                    break
                except Exception:
                    if p.poll() is not None:
                        break
                    time.sleep(0.1)
            check("隔离 Rust 服务已启动", up)
            if not up:
                return
            during = ask_discovery(dport)
            check("端口被占期间不抢答（旧服务仍在）", during == "", during)
            blocker.close()
            got = ""
            for _ in range(16):
                got = ask_discovery(dport)
                if (":%d" % tport) in got:
                    break
                time.sleep(0.35)
            check("端口释放后 Rust 自动接管发现并回自己的端口",
                  got.startswith("AGENTDASH!") and got.endswith(":%d" % tport), got)
        finally:
            try:
                blocker.close()
            except Exception:
                pass
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill(); p.wait(timeout=5)


def main():
    global OK, FAIL
    print("== r0.24 legacy takeover + discovery retry gate ==")
    disc = open(DISCOVERY, encoding="utf-8").read()
    check("发现线程 bind 失败不再退出",
          "match UdpSocket::bind" in disc and "RETRY_SECS" in disc
          and "Duration::from_secs(RETRY_SECS)" in disc)
    check("发现重试带单测", "discovery_retries_when_port_busy" in disc)

    clean = open(CLEANUP, "rb").read().decode("utf-8", "replace")
    check("清理脚本停旧 Python 进程",
          "Name -match '^pythonw?\\.exe$'" in clean and "CommandLine -match 'agentdash'" in clean)
    check("清理脚本把旧自启值移出 HKCU Run",
          "Remove-ItemProperty" in clean and "legacy-run-backup.reg" in clean
          and "Name -ne 'AgentDashRust'" in clean)
    check("清理脚本先备份再改注册表",
          clean.index("reg.exe export") < clean.index("Remove-ItemProperty"))
    check("清理脚本仍等端口释放", ":8866 " in clean and "18865" in clean)

    pkg = open(PACKAGE, encoding="utf-8").read()
    check("打包带 Python 运行时 + zoomcam + APK + 依赖",
          'copy_tree(root, "runtime/python", "runtime/python")' in pkg
          and 'copy_one(root, "zoomcam/zoomcam.py", "zoomcam/zoomcam.py")' in pkg
          and 'copy_one(root, "apk/dist/agent-dash.apk", "apk/dist/agent-dash.apk")' in pkg
          and "verify_dep(name)" in pkg)
    check("依赖固定 sha256 校验", "EXPECTED_DEPS" in pkg and "dependency sha256 mismatch" in pkg)
    check("启动器把虚拟摄像头指到包内文件",
          "set AGENTDASH_PYTHON=%~dp0runtime\\\\python\\\\python.exe" in pkg
          and "set AGENTDASH_ZOOMCAM=%~dp0zoomcam\\\\zoomcam.py" in pkg)
    check("启动器启用桥并固定 8868/8869（手机端写死端口）",
          "set AGENTDASH_RUST_BRIDGE=1" in pkg
          and "set AGENTDASH_RUST_CAM_PORT=8868" in pkg
          and "set AGENTDASH_RUST_MIC_PORT=8869" in pkg)
    check("首启安装先查 OBS 是否已装再 UAC",
          "DisplayName -like 'OBS Studio*'" in pkg and "-Verb RunAs -Wait" in pkg)
    check("首启安装先查 VB-CABLE 驱动再 UAC",
          "DriverDesc" in pkg and "CABLE|VB-Audio" in pkg)
    check("启动器改名正式版口径",
          'write_bat(os.path.join(root, "启动AgentDash.bat"), launch)' in pkg
          and "验证版" not in pkg)

    api = open(API, encoding="utf-8").read()
    check("说明页路由接线", '"/setup" | "/desktop" | "/homescreen"' in api
          and "crate::pages::response" in api)
    check("页面桥存在且 token 走 stdin",
          os.path.isfile(PAGES) and "Stdio::piped()" in open(PAGES, encoding="utf-8").read())

    discovery_takeover_test()

    print("RESULT pass=%d fail=%d skip=%d" % (OK, FAIL, SKIP))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
