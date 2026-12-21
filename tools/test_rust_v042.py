#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.42 闸门：自动更新改「就地更新」+ 保留运行态 + 预置端口放行。

背景（r0.41 联网更新实测，2026-12-20）：
  ① 安装脚本只搬 apps.json / license_state.json，没搬 window-keeper.json；
  ② 新版解压到版本化新目录 AgentDash-Rust-<版本>，Windows 防火墙按 exe 路径绑定的
     放行规则失效，新路径弹窗被取消后生成阻止规则 → 手机连不上。
长生天尊经 LABOR t_a6a927394360 批准 r0.42 改就地更新。

验证：
  1) rust/VERSION >= r0.42 / CHANGELOG 已记；
  2) updater.rs：build_install_ps1 就地覆盖旧目录、保留 7 个运行态路径、不再建新版本目录/
     不改 Run 键与快捷方式、调用 ensure_firewall.ps1 与 --hook-install、清理 stage；
  3) tools/ensure_firewall.ps1 存在（纯 ASCII）：AGENT-DASH-RUST-TCP/UDP 端口规则，缺才 RunAs；
     package_rust.py 打包它；build_setup.py [Run] 启动前调用它；
  4) 单测 install_script_is_in_place_and_preserves_state 存在；
  5) 敏感零命中；
  6) cargo test 全量串行（>= 137 项）；
  7) 本地 mock 清单 e2e：install 就地覆盖旧目录（VERSION/index.html 变新）、
     apps.json/license_state.json/window-keeper.json 原样保留、无新版本目录、stage 清理、
     拉起旧目录启动器；
  8) 若 zip 已构建：核对包内 VERSION=r0.42、tools/ensure_firewall.ps1 在包内、exe 与
     target/release 一致（防「只 cargo test 不 cargo build --release」）。
"""
import hashlib
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
UPD = os.path.join(RUST, "src", "updater.rs")
FW = os.path.join(ROOT, "tools", "ensure_firewall.ps1")
PKG = os.path.join(RUST, "tools", "package_rust.py")
SETUP = os.path.join(RUST, "tools", "build_setup.py")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.42.zip")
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


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def in_place_e2e():
    td = tempfile.mkdtemp(prefix="agentdash-v042-e2e-")
    inst = os.path.join(td, "install")
    inst_dash = os.path.join(inst, "dashboard")
    os.makedirs(inst_dash)
    token = "v" * 32
    apps_p = os.path.join(inst_dash, "apps.json")
    lic_p = os.path.join(inst_dash, "license_state.json")
    wk_p = os.path.join(inst, "window-keeper.json")
    open(apps_p, "w", encoding="utf-8").write(json.dumps({"token": token, "lang": "zh"}))
    open(lic_p, "w", encoding="utf-8").write('{"pro":true,"trial_start":1}')
    open(wk_p, "w", encoding="utf-8").write('{"apps":[{"process":"brave","x":1,"y":2,"w":300,"h":200}]}')
    open(os.path.join(inst_dash, "index.html"), "w", encoding="utf-8").write("<html>old</html>")
    open(os.path.join(inst, "VERSION"), "w", encoding="utf-8").write("r9.98")
    before = {p: sha(p) for p in (apps_p, lic_p, wk_p)}

    zpath = os.path.join(td, "AgentDash-Rust-r9.99.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("AgentDash-Rust-r9.99/启动AgentDash.bat",
                   "@echo off\r\necho launched > \"%~dp0launched.txt\"\r\n")
        z.writestr("AgentDash-Rust-r9.99/VERSION", "r9.99")
        z.writestr("AgentDash-Rust-r9.99/dashboard/index.html", "<html>new</html>")
        z.writestr("AgentDash-Rust-r9.99/dashboard/apps.json", "{}\n")
        z.writestr("AgentDash-Rust-r9.99/tools/ensure_firewall.ps1", "# fw\n")
    zbytes = open(zpath, "rb").read()
    sha_z = hashlib.sha256(zbytes).hexdigest()
    mport = free_tcp()
    manifest = {"version": "r9.99", "filename": "AgentDash-Rust-r9.99.zip", "size": len(zbytes),
                "sha256": sha_z, "download_url": "http://127.0.0.1:%d/AgentDash-Rust-r9.99.zip" % mport,
                "note": "e2e"}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/manifest.json":
                body = json.dumps(manifest).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.end_headers(); self.wfile.write(body)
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
        "AGENTDASH_RUST_UPDATE_TEST_ROOT": inst,
        "AGENTDASH_DASHBOARD_DIR": inst_dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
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
        check("隔离服务已启动", up)
        if up:
            chk = call("/api/update/check")[1]
            check("check 识别 r9.99", '"has_update":true' in chk and "r9.99" in chk, chk[:200])
            call("/api/update/download", "POST")
            st = ""
            for _ in range(150):
                st = call("/api/update/status")[1]
                if '"status":"downloaded"' in st or '"status":"error"' in st:
                    break
                time.sleep(0.1)
            check("download 完成（size+sha256 校验）", '"status":"downloaded"' in st, st[:200])
            call("/api/update/install", "POST")
            marker = os.path.join(inst, "launched.txt")
            ok = False
            for _ in range(200):
                if os.path.isfile(marker):
                    ok = True; break
                time.sleep(0.1)
            check("install 拉起旧目录启动器（launched.txt 出现在旧根）", ok)
            check("install 就地覆盖：VERSION=r9.99",
                  open(os.path.join(inst, "VERSION"), encoding="utf-8").read().strip() == "r9.99")
            check("install 就地覆盖：dashboard/index.html 为新版",
                  open(os.path.join(inst_dash, "index.html"), encoding="utf-8").read() == "<html>new</html>")
            check("install 包内 tools/ensure_firewall.ps1 已覆盖进旧目录",
                  os.path.isfile(os.path.join(inst, "tools", "ensure_firewall.ps1")))
            after = {p: sha(p) for p in (apps_p, lic_p, wk_p)}
            check("apps.json 哈希不变（token 不丢）", before[apps_p] == after[apps_p])
            check("license_state.json 哈希不变（Pro 不丢）", before[lic_p] == after[lic_p])
            check("window-keeper.json 哈希不变（窗口位置不丢）", before[wk_p] == after[wk_p])
            check("不再创建新版本目录", not os.path.isdir(os.path.join(inst, "AgentDash-Rust-r9.99")))
            time.sleep(0.6)
            stage_left = [n for n in os.listdir(td) if n.startswith("AgentDash-Rust-stage-")]
            check("临时 stage 目录已清理", not stage_left, str(stage_left))
            ps1s = [n for n in os.listdir(td) if n.endswith(".ps1")]
            if ps1s:
                raw = open(os.path.join(td, ps1s[0]), "rb").read()
                txt = raw.decode("utf-8-sig", "replace")
                check("安装 ps1 带 UTF-8 BOM", raw.startswith(b"\xef\xbb\xbf"))
                check("安装 ps1：正式分支就地更新 + 端口放行 + 钩子 + 清理 stage",
                      all(k in txt for k in ("$oldRoot", "ensure_firewall.ps1", "--hook-install",
                                             "Remove-Item -LiteralPath $stage"))
                      and "CreateShortcut" not in txt and "Set-ItemProperty" not in txt
                      and "taskkill" not in txt)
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
    print("== r0.42 rust in-place auto-update + preserve state + firewall port rules ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.42", digits.isdigit() and int(digits) >= 42, rv)
    check("CHANGELOG 已记 r0.42", "## r0.42" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.42", "### r0.42" in text(os.path.join(RUST, "SPEC.md")))

    usrc = text(UPD)
    prod = usrc.split("#[cfg(test)]")[0]  # 生产代码（单测里的否定断言字符串不算）
    check("build_install_ps1 存在且 install_json 调用它",
          "fn build_install_ps1(" in usrc and "build_install_ps1(&zip, &old_root, &stage, &version)" in usrc)
    check("解压到临时 stage 而非新版本目录",
          "Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force" in usrc
          and "AgentDash-Rust-stage-" in usrc and "AgentDash-Rust-{}" not in usrc)
    check("保留清单含 apps.json / license_state.json / window-keeper.json",
          all(k in usrc for k in ("'dashboard\\apps.json'", "'dashboard\\license_state.json'",
                                  "'window-keeper.json'", "'dashboard\\device_id.json'",
                                  "'dashboard\\usage.jsonl'", "'dashboard\\usage.state.json'")))
    check("不再改 Run 键 / 快捷方式 / 建新目录",
          "CreateShortcut" not in prod and "Set-ItemProperty" not in prod and "$newRoot" not in prod)
    check("复制后调用 ensure_firewall.ps1 与 --hook-install",
          "ensure_firewall.ps1" in usrc and "--hook-install" in usrc)
    check("覆盖文件带重试（等旧进程释放 exe 锁）", "Copy-Item -LiteralPath $_.FullName -Destination $dst -Force -ErrorAction Stop" in usrc)
    check("结束后清理 stage 目录", "Remove-Item -LiteralPath $stage -Recurse -Force" in usrc)
    check("单测 install_script_is_in_place_and_preserves_state",
          "fn install_script_is_in_place_and_preserves_state()" in usrc)

    check("tools/ensure_firewall.ps1 存在且纯 ASCII",
          os.path.isfile(FW) and all(ord(c) < 128 for c in text(FW)))
    fws = text(FW)
    check("端口规则名与端口齐：TCP 18865/8868/8869 + UDP 8866",
          "AGENT-DASH-RUST-TCP" in fws and "localport=18865,8868,8869" in fws
          and "AGENT-DASH-RUST-UDP" in fws and "localport=8866" in fws and "profile=any" in fws)
    check("缺规则才提权（RunAs）+ 取消不阻塞", "-Verb RunAs" in fws and "catch { }" in fws and "exit 0" in fws)
    check("package_rust.py 打包 ensure_firewall.ps1",
          'copy_one(root, "tools/ensure_firewall.ps1", "tools/ensure_firewall.ps1")' in text(PKG))
    setups = text(SETUP)
    run_sec = setups.split("[Run]")[1].split("[UninstallDelete]")[0] if "[Run]" in setups else ""
    check("build_setup.py [Run] 启动前调用 ensure_firewall.ps1",
          "ensure_firewall.ps1" in run_sec and "start-hidden.vbs" in run_sec
          and run_sec.index("ensure_firewall.ps1") < run_sec.index("start-hidden.vbs"))

    # 敏感扫描（仅本次改动文件；兑换码前缀区分大小写避免文件名误报）
    priv = re.compile(r'((?i:sk-[A-Za-z0-9]{16,})|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (UPD, FW, PKG, SETUP):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # cargo test 全量串行
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed; (\d+) ignored", p.stdout)
    check("单测数 >= 137（含 1 项新单测；live 测 ignored）",
          bool(m) and int(m.group(1)) >= 137 and int(m.group(2)) >= 1, tail)

    # 本地 mock 清单 e2e（就地覆盖 + 运行态保留）
    if os.path.isfile(EXE):
        in_place_e2e()
    else:
        check("release exe 存在（先 cargo build --release）", False, EXE)

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            check("zip 内 VERSION = r0.42",
                  "AgentDash-Rust-r0.42/VERSION" in names and
                  z.read("AgentDash-Rust-r0.42/VERSION").decode().strip() == "r0.42")
            check("zip 内含 tools/ensure_firewall.ps1",
                  "AgentDash-Rust-r0.42/tools/ensure_firewall.ps1" in names)
            rel_exe = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
            if os.path.isfile(rel_exe):
                a = hashlib.md5(open(rel_exe, "rb").read()).hexdigest()
                b = hashlib.md5(z.read("AgentDash-Rust-r0.42/agentdash-rust.exe")).hexdigest()
                check("zip 内 exe 与 target/release 一致（已 cargo build --release）", a == b, a + " vs " + b)
    else:
        print("SKIP zip 未构建（打包后重跑本闸门）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
