#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.28 闸门：修「录音尾音被吃」+ 托盘右键回调 + 自动更新本地端到端。

验证：
  1) audio_sink：预缓冲 8 帧 / 上限 18 帧 / 水位丢最旧 / 漂移重采样 / 新连接重置；
     单测模拟手机时钟快 0.56% 跑 60 秒，延迟不超 360ms、无丢帧；
  2) /api/mic/status 暴露 qms/under/drop/drift 诊断字段；
  3) tray.rs 在 TRAY_CALLBACK 里按 lParam 低 16 位分发右键/双击（不是 match msg）；
     隔离实例实测右键弹出菜单窗口 #32768；
  4) 自动更新 test mode 本地 mock 清单：check → download → sha256/size 校验 →
     install 就地覆盖旧安装目录（r0.42 起）、保留 apps.json/license_state/window-keeper、
     拉起启动器、清理 stage；生成的 ps1 带 BOM，正式分支含端口放行/钩子、不再改
     快捷方式/Run，测试分支不 taskkill。
"""
import ctypes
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
import zipfile
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
SINK = os.path.join(RUST, "src", "audio_sink.rs")
BRIDGE = os.path.join(RUST, "src", "bridge_service.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
UPD = os.path.join(RUST, "src", "updater.rs")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def base_env(td, port, dport):
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT", "AGENTDASH_RUST_TRAY"):
        env.pop(k, None)
    return env


def tray_live_test():
    u = ctypes.windll.user32
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND

    def classes():
        out = []
        def cb(h, l):
            buf = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(h, buf, 256)
            out.append((h, buf.value))
            return True
        u.EnumWindows(proc_type(cb), 0)
        return out

    td = tempfile.mkdtemp(prefix="agentdash-v028-tray-")
    apps = os.path.join(td, "apps.json")
    open(apps, "w", encoding="utf-8").write(json.dumps({"token": "t" * 32, "lang": "zh"}))
    env = base_env(td, free_tcp(), free_tcp())
    env["AGENTDASH_RUST_CONFIG_PATH"] = apps
    env["AGENTDASH_RUST_TRAY"] = "on"
    env["AGENTDASH_RUST_UPDATE_STATE"] = os.path.join(td, "u.json")
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    try:
        tray = None
        for _ in range(100):
            for h, cls in classes():
                if cls.startswith("AgentDashRustTray_"):
                    tray = h; break
            if tray: break
            time.sleep(0.1)
        check("隔离实例托盘窗口已创建", bool(tray), tray)
        time.sleep(0.4)
        if tray:
            u.PostMessageW(tray, 0x8001, 1, 0x0205)  # TRAY_CALLBACK + WM_RBUTTONUP
            appeared = False
            for _ in range(30):
                time.sleep(0.1)
                if u.FindWindowW("#32768", None) or any(c == "#32768" for _, c in classes()):
                    appeared = True
                    break
            check("右键托盘弹出菜单窗口 #32768", appeared)
            u.PostMessageW(tray, 0x0010, 0, 0)  # WM_CLOSE 清理图标
            time.sleep(0.2)
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close(); errf.close()


def updater_e2e():
    td = tempfile.mkdtemp(prefix="agentdash-v028-upd-")
    pkg = os.path.join(td, "pkg")
    dash = os.path.join(pkg, "dashboard")
    os.makedirs(dash)
    open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write("<html>ok</html>")
    token = "u" * 32
    open(os.path.join(dash, "apps.json"), "w", encoding="utf-8").write(
        json.dumps({"token": token, "lang": "zh"}))
    open(os.path.join(dash, "license_state.json"), "w", encoding="utf-8").write('{"pro":true}')
    # r0.42：就地更新目标（TEST_ROOT 即「旧安装目录」）预置三份运行态文件
    inst = os.path.join(td, "install")
    inst_dash = os.path.join(inst, "dashboard")
    os.makedirs(inst_dash)
    token = "u" * 32
    open(os.path.join(inst_dash, "apps.json"), "w", encoding="utf-8").write(
        json.dumps({"token": token, "lang": "zh"}))
    open(os.path.join(inst_dash, "license_state.json"), "w", encoding="utf-8").write('{"pro":true}')
    open(os.path.join(inst, "window-keeper.json"), "w", encoding="utf-8").write(
        '{"apps":[{"process":"brave"}]}')
    zpath = os.path.join(td, "AgentDash-Rust-r9.99.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("AgentDash-Rust-r9.99/启动AgentDash.bat",
                   "@echo off\r\necho launched > \"%~dp0launched.txt\"\r\n")
        z.writestr("AgentDash-Rust-r9.99/VERSION", "r9.99")
        z.writestr("AgentDash-Rust-r9.99/dashboard/index.html", "<html>new</html>")
        z.writestr("AgentDash-Rust-r9.99/dashboard/apps.json", "{}\n")
    zbytes = open(zpath, "rb").read()
    sha = hashlib.sha256(zbytes).hexdigest()
    mport = free_tcp()
    manifest = {"version": "r9.99", "filename": "AgentDash-Rust-r9.99.zip", "size": len(zbytes),
                "sha256": sha, "download_url": "http://127.0.0.1:%d/AgentDash-Rust-r9.99.zip" % mport,
                "note": "e2e"}
    mbytes = json.dumps(manifest).encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/manifest.json":
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.end_headers(); self.wfile.write(mbytes)
            elif self.path == "/AgentDash-Rust-r9.99.zip":
                self.send_response(200); self.send_header("Content-Length", str(len(zbytes)))
                self.end_headers(); self.wfile.write(zbytes)
            else:
                self.send_response(404); self.end_headers()
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", mport), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port, dport = free_tcp(), free_tcp()
    env = base_env(td, port, dport)
    env.update({
        "AGENTDASH_RUST_UPDATE_TEST": "1",
        "AGENTDASH_RUST_UPDATE_MANIFEST": "http://127.0.0.1:%d/manifest.json" % mport,
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "update-state.json"),
        "AGENTDASH_RUST_UPDATE_TEST_ROOT": os.path.join(td, "install"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": os.path.join(dash, "apps.json"),
        "AGENTDASH_RUST_TRAY": "off",
    })
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port

    def call(path, method="GET"):
        req = urllib.request.Request(base + path, method=method, headers={"X-Token": token})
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
                    up = True; break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离更新测试服务已启动", up)
        if up:
            chk = call("/api/update/check")[1]
            check("check 识别到 r9.99 更新", '"has_update":true' in chk and "r9.99" in chk, chk[:200])
            call("/api/update/download", "POST")
            st = ""
            for _ in range(120):
                st = call("/api/update/status")[1]
                if '"status":"downloaded"' in st or '"status":"error"' in st:
                    break
                time.sleep(0.1)
            check("download 完成且状态 downloaded", '"status":"downloaded"' in st, st[:200])
            call("/api/update/install", "POST")
            marker = os.path.join(inst, "launched.txt")
            ok = False
            for _ in range(180):
                if os.path.isfile(marker):
                    ok = True; break
                time.sleep(0.1)
            check("install 就地覆盖旧目录并拉起启动器", ok)
            ver_ok = os.path.isfile(os.path.join(inst, "VERSION")) and open(
                os.path.join(inst, "VERSION"), encoding="utf-8").read().strip() == "r9.99"
            html_ok = os.path.isfile(os.path.join(inst, "dashboard", "index.html")) and open(
                os.path.join(inst, "dashboard", "index.html"), encoding="utf-8").read() == "<html>new</html>"
            check("install 覆盖为新版文件（VERSION/dashboard/index.html）", ver_ok and html_ok)
            app_ok = os.path.isfile(os.path.join(inst_dash, "apps.json")) and token in open(
                os.path.join(inst_dash, "apps.json"), encoding="utf-8").read()
            lic_ok = os.path.isfile(os.path.join(inst_dash, "license_state.json")) and '"pro":true' in open(
                os.path.join(inst_dash, "license_state.json"), encoding="utf-8").read()
            wk_ok = os.path.isfile(os.path.join(inst, "window-keeper.json")) and "brave" in open(
                os.path.join(inst, "window-keeper.json"), encoding="utf-8").read()
            check("install 保留 apps.json（token 不丢）/license_state/window-keeper",
                  app_ok and lic_ok and wk_ok)
            check("install 不再创建新版本目录",
                  not os.path.isdir(os.path.join(inst, "AgentDash-Rust-r9.99")))
            time.sleep(0.6)
            stage_left = [n for n in os.listdir(td) if n.startswith("AgentDash-Rust-stage-")]
            check("install 清理临时 stage 目录", not stage_left, str(stage_left))
            ps1s = [n for n in os.listdir(td) if n.endswith(".ps1")]
            if ps1s:
                raw = open(os.path.join(td, ps1s[0]), "rb").read()
                txt = raw.decode("utf-8-sig", "replace")
                check("生成的 ps1 带 UTF-8 BOM", raw.startswith(b"\xef\xbb\xbf"))
                check("正式分支就地更新：保留运行态 + 端口放行 + 钩子",
                      all(k in txt for k in ("$oldRoot", "window-keeper.json", "apps.json",
                                             "license_state.json", "ensure_firewall.ps1", "--hook-install"))
                      and "CreateShortcut" not in txt and "Set-ItemProperty" not in txt)
                check("测试分支不 taskkill",
                      "AGENTDASH_RUST_UPDATE_TEST" in txt and "taskkill" not in txt)
            else:
                check("生成安装 ps1", False, "missing")
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close(); errf.close()
        srv.shutdown()


def main():
    global OK, FAIL
    print("== r0.28 mic tail + tray callback + updater e2e gate ==")
    sink = open(SINK, encoding="utf-8").read()
    check("audio_sink 预缓冲/上限对齐 Python（8/18 帧）",
          "PREFILL_FRAMES: usize = 8" in sink and "MAX_FRAMES: usize = 18" in sink)
    check("audio_sink 有水位丢最旧 + 漂移重采样 + 新连接重置",
          "dropped_frames" in sink and "fn resample" in sink and "fn track_drift" in sink
          and "fn reset" in sink and "g.reset()" in sink)
    bridge = open(BRIDGE, encoding="utf-8").read()
    check("mic status 暴露 qms/under/drop/drift 诊断",
          all(k in bridge for k in ('\\"qms\\":', '\\"under\\":', '\\"drop\\":', '\\"drift\\":')))
    tray = open(TRAY, encoding="utf-8").read()
    check("托盘按 TRAY_CALLBACK + lParam 低 16 位分发",
          "if msg == TRAY_CALLBACK" in tray and "(lparam as u32) & 0xFFFF" in tray
          and "WM_RBUTTONUP | WM_CONTEXTMENU => { show_menu(hwnd)" in tray)
    upd = open(UPD, encoding="utf-8").read()
    check("updater 测试模式可重定向且 ps1 写 BOM",
          "AGENTDASH_RUST_UPDATE_TEST_ROOT" in upd and "0xEF, 0xBB, 0xBF" in upd)
    upd_prod = upd.split("#[cfg(test)]")[0]
    check("updater 就地更新：保留运行态文件 + 端口放行 + 钩子（不再改快捷方式/Run）",
          all(k in upd_prod for k in ("Copy-Item", "window-keeper.json", "ensure_firewall.ps1", "--hook-install"))
          and "CreateShortcut" not in upd_prod and "$newRoot" not in upd_prod)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "audio_sink", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=300)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-5:])
    check("audio_sink 单测 4 项通过（含 60 秒漂移模拟）", p.returncode == 0, tail)

    tray_live_test()
    updater_e2e()
    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
