#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.30 闸门：VB-CABLE 默认播放守护 + 无窗口启动 + Rust 更新清单识别。

验证：
  1) audio_guard.rs 有 is_cable_name / pick_restore_target / save_original / restore_original，
     main 注册守护线程和 --render-guard-once / --restore-audio，托盘退出前恢复默认播放；
  2) 打包产出 start-hidden.vbs + bat 里"关窗口不影响使用"说明 + 退出恢复调用；
     快捷方式 / 自启 / 安装器 / 更新器都指隐藏启动器；
  3) cargo test audio_guard 单测通过；
  4) --render-guard-once / --restore-audio 实跑（当前默认不是虚拟线时不改设备）；
  5) 隔离实例：Python v* 清单不会误报"已是最新"，状态为 unavailable 且给出说明；
  6) 无窗口启动器实跑：bat 写出 marker（不出现可见黑窗由 WScript.Run 窗口样式 0 保证）。
"""
import hashlib
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
GUARD = os.path.join(RUST, "src", "audio_guard.rs")
MAIN = os.path.join(RUST, "src", "main.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
PKG = os.path.join(RUST, "tools", "package_rust.py")
SHORTCUT = os.path.join(RUST, "tools", "make_shortcuts.bat")
SETUP = os.path.join(RUST, "tools", "build_setup.py")
UPD = os.path.join(RUST, "src", "updater.rs")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def text(path):
    return open(path, encoding="utf-8").read()


def main():
    global OK, FAIL
    print("== r0.30 VB-CABLE playback guard + hidden launcher + update manifest ==")
    g = text(GUARD)
    check("audio_guard 有虚拟线识别与恢复目标选择",
          "pub fn is_cable_name" in g and "pub fn pick_restore_target" in g
          and '"virtual cable"' in g and '"vb-audio"' in g)
    check("audio_guard 有启动保存/退出恢复",
          "pub fn save_original" in g and "pub fn restore_original" in g
          and "audio_default_backup.json" in g)
    check("SetDefaultEndpoint 走 IPolicyConfig vtable 索引 13",
          "_pad: [usize; 13]" in g and "set_default_endpoint" in g
          and "f8679f50_850a_41cf_9c72_430f290290c8" in g)
    m = text(MAIN)
    check("main 注册守护线程与两个单次检查 CLI",
          "mod audio_guard;" in m and "audio_guard::start();" in m
          and '"--render-guard-once"' in m and '"--restore-audio"' in m)
    check("托盘退出前恢复默认播放",
          "crate::audio_guard::restore_original();" in text(TRAY))

    pkg = text(PKG)
    check("打包生成无窗口启动器 start-hidden.vbs",
          "LAUNCH_VBS" in pkg and 'write_bat(os.path.join(root, "start-hidden.vbs"), LAUNCH_VBS)' in pkg
          and 'sh.Run' in pkg)
    check("启动 bat 告诉用户关窗口不影响使用 + 退出恢复",
          "You can close this window: the service keeps running" in pkg
          and "直接关掉本窗口不影响使用" in pkg
          and "--restore-audio" in pkg)
    check("快捷方式走隐藏启动器（有回退）",
          "start-hidden.vbs" in text(SHORTCUT) and "start-rust-test.bat" in text(SHORTCUT))
    check("Setup 安装器走隐藏启动器",
          "start-hidden.vbs" in text(SETUP) and "wscript.exe" in text(SETUP))
    u = text(UPD)
    check("更新器走 Rust 专用清单 + 隐藏启动器",
          "latest-rust.json" in u and "start-hidden.vbs" in u)
    check("Python v* 清单不再报已是最新",
          '"unavailable"' in u and "Rust 专用 r* 清单尚未发布" in u)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "audio_guard", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=300)
    check("audio_guard 单测通过（5 项）", p.returncode == 0,
          "\n".join((p.stdout + p.stderr).strip().splitlines()[-5:]))

    # 单次 CLI 实跑（当前默认不是虚拟线 → restored=false，不改设备）
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_PORT": str(free_tcp()),
        "AGENTDASH_RUST_DISCOVER_PORT": str(free_tcp()),
    })
    for flag in ("--render-guard-once", "--restore-audio"):
        r = subprocess.run([EXE, flag], cwd=RUST, env=env, capture_output=True, text=True, timeout=20)
        out = r.stdout.strip()
        ok = False
        try:
            j = json.loads(out)
            ok = r.returncode == 0 and j.get("ok") is True and j.get("restored") is False
        except Exception:
            pass
        check("CLI %s 实跑且不误改默认播放" % flag, ok, out[:200] + r.stderr[:200])

    # 无窗口启动器：临时目录里放一个假 bat，验证 vbs 能拉起它
    with tempfile.TemporaryDirectory(prefix="agentdash-v030-launch-") as td:
        # 直接 import 打包脚本的常量，避免从三引号里手工切（VBS 内含 """ 序列）。
        sys.path.insert(0, os.path.join(RUST, "tools"))
        import package_rust
        frag = package_rust.LAUNCH_VBS
        vbs = os.path.join(td, "start-hidden.vbs")
        open(vbs, "w", encoding="utf-8", newline="\r\n").write(frag)
        marker = os.path.join(td, "launched.txt")
        open(os.path.join(td, "start-rust-test.bat"), "w", encoding="utf-8", newline="\r\n").write(
            "@echo off\r\necho ok > \"%s\"\r\nexit /b 0\r\n" % marker)
        wscript = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "wscript" + ".exe")
        r = subprocess.run([wscript, "//B", vbs], cwd=td, capture_output=True, text=True, timeout=20)
        ok = False
        for _ in range(30):
            if os.path.isfile(marker):
                ok = True
                break
            time.sleep(0.1)
        check("无窗口启动器拉起目标 bat", ok, r.stderr[:200])

    # 隔离实例：Python v* 清单不能误报"已是最新"
    td = tempfile.mkdtemp(prefix="agentdash-v030-update-")
    token = "t" * 32
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write("<html></html>")
    open(os.path.join(dash, "apps.json"), "w", encoding="utf-8").write(
        json.dumps({"token": token, "lang": "zh"}))
    mport = free_tcp()
    manifest = {"version": "v1.67", "date": "2026-12-11", "download_url": "",
                "sha256": "a" * 64, "size": 1, "filename": "AgentDash-PC-v1.67.zip",
                "note": "Python line"}
    mbytes = json.dumps(manifest).encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(mbytes)
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", mport), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = free_tcp()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(free_tcp()),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "update.json"),
        "AGENTDASH_RUST_UPDATE_TEST": "1",
        "AGENTDASH_RUST_UPDATE_MANIFEST": "http://127.0.0.1:%d/manifest.json" % mport,
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": os.path.join(dash, "apps.json"),
    })
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    proc = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port

    def call(path):
        req = urllib.request.Request(base + path, headers={"X-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(100):
            try:
                if call("/api/ping")[0] == 200:
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离更新实例已启动", up)
        if up:
            chk = call("/api/update/check")[1]
            st = call("/api/update/status")[1]
            cj = json.loads(chk)
            sj = json.loads(st)
            check("Python v* 清单 has_update=false", cj.get("has_update") is False, chk[:200])
            check("状态为 unavailable（不误报已是最新）", sj.get("status") == "unavailable", st[:200])
            check("说明写明 Rust r* 清单尚未发布", "r*" in sj.get("error", ""), sj.get("error", "")[:120])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        outf.close(); errf.close()
        srv.shutdown()

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
