#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.44 闸门：修「查到 r0.43 却点不到更新」（旧包状态污染 + 前端按钮条件）。

用户真机反馈：r0.42 点检查更新能识别线上 r0.43，但没有可点的更新入口。
根因：check_json() 只 patch status/latest/manifest，不清上一轮的
percent/file/downloaded/size；前端又只在 status === 'downloaded' 显示按钮。

验证：
  1) VERSION / CHANGELOG / SPEC 记为 r0.44；
  2) updater.rs：reset_download_state_fields 在 check 两个分支都调用 + 单测存在；
  3) index.html：按钮在 available/downloaded/error 都显示；beginUpdateFlow 有
     「是否下载」+「是否安装」两次确认，绝不静默 install；
  4) i18n parity 四项空；敏感零命中；
  5) cargo test 全量串行（>= 141 passed）；
  6) 本地 mock e2e：预置旧包 100% 污染状态 → check 后四项清零 → download 校验
     → install 就地覆盖 + 三份运行态哈希不变 + 无新版本目录 + stage 清理。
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
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
UPD = os.path.join(RUST, "src", "updater.rs")
INDEX = os.path.join(DASH, "index.html")
UI_ZH = os.path.join(DASH, "i18n.py")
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


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def stale_state_e2e():
    td = tempfile.mkdtemp(prefix="agentdash-v044-e2e-")
    inst = os.path.join(td, "install")
    inst_dash = os.path.join(inst, "dashboard")
    os.makedirs(inst_dash)
    token = "v" * 32
    apps_p = os.path.join(inst_dash, "apps.json")
    lic_p = os.path.join(inst_dash, "license_state.json")
    wk_p = os.path.join(inst, "window-keeper.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        f.write(json.dumps({"token": token, "lang": "zh"}))
    with open(lic_p, "w", encoding="utf-8") as f:
        f.write('{"pro":true,"trial_start":1}')
    with open(wk_p, "w", encoding="utf-8") as f:
        f.write('{"apps":[{"process":"brave","x":1,"y":2,"w":300,"h":200}]}')
    with open(os.path.join(inst_dash, "index.html"), "w", encoding="utf-8") as f:
        f.write("<html>old</html>")
    with open(os.path.join(inst, "VERSION"), "w", encoding="utf-8") as f:
        f.write("r9.98")
    before = {p: sha(p) for p in (apps_p, lic_p, wk_p)}

    # 构造「上一轮下载完的旧包」污染状态
    stale_zip = os.path.join(td, "AgentDash-Rust-r9.98.zip")
    with open(stale_zip, "wb") as f:
        f.write(b"stale" * 100)
    state_p = os.path.join(td, "update-state.json")
    with open(state_p, "w", encoding="utf-8") as f:
        json.dump({
            "status": "downloaded", "current": "r9.98", "latest": "r9.98",
            "percent": 100, "file": stale_zip, "downloaded": len(b"stale" * 100),
            "size": len(b"stale" * 100), "error": "", "checked_at": 1,
            "ts": 1, "manifest": None,
        }, f)

    zpath = os.path.join(td, "AgentDash-Rust-r9.99.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("AgentDash-Rust-r9.99/启动AgentDash.bat",
                   "@echo off\r\necho launched > \"%~dp0launched.txt\"\r\n")
        z.writestr("AgentDash-Rust-r9.99/VERSION", "r9.99")
        z.writestr("AgentDash-Rust-r9.99/dashboard/index.html", "<html>new</html>")
        z.writestr("AgentDash-Rust-r9.99/dashboard/apps.json", "{}\n")
        z.writestr("AgentDash-Rust-r9.99/tools/ensure_firewall.ps1", "# fw\n")
    zbytes = open(zpath, "rb").read()
    manifest = {
        "version": "r9.99", "filename": "AgentDash-Rust-r9.99.zip",
        "size": len(zbytes), "sha256": hashlib.sha256(zbytes).hexdigest(),
        "download_url": "http://127.0.0.1:%d/AgentDash-Rust-r9.99.zip" % free_tcp(),
        "note": "e2e",
    }
    mport = int(manifest["download_url"].split(":")[-1].split("/")[0])

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/manifest.json":
                body = json.dumps(manifest).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/AgentDash-Rust-r9.99.zip":
                self.send_response(200)
                self.send_header("Content-Length", str(len(zbytes)))
                self.end_headers()
                self.wfile.write(zbytes)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", mport), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port, dport = free_tcp(), free_tcp()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_RUST_UPDATE_TEST": "1",
        "AGENTDASH_RUST_UPDATE_MANIFEST": "http://127.0.0.1:%d/manifest.json" % mport,
        "AGENTDASH_RUST_UPDATE_STATE": state_p,
        "AGENTDASH_RUST_UPDATE_TEST_ROOT": inst,
        "AGENTDASH_DASHBOARD_DIR": inst_dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT", "AGENTDASH_RUST_TRAY"):
        env.pop(k, None)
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
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离服务已启动", up)
        if not up:
            return
        raw = call("/api/update/status")[1]
        check("预置旧包 100% 污染已生效", '"percent":100' in raw and "r9.98.zip" in raw, raw[:300])
        chk = call("/api/update/check")[1]
        check("check 识别 r9.99", '"has_update":true' in chk and "r9.99" in chk, chk[:200])
        st = call("/api/update/status")[1]
        try:
            s = json.loads(st)
        except Exception:
            s = {}
        check("check 后 status=available", s.get("status") == "available", st[:300])
        check("check 后旧包 100% 清零",
              s.get("percent") == 0 and s.get("file") == "" and
              s.get("downloaded") == 0 and s.get("size") == 0, st[:300])
        call("/api/update/download", "POST")
        for _ in range(150):
            st = call("/api/update/status")[1]
            if '"status":"downloaded"' in st or '"status":"error"' in st:
                break
            time.sleep(0.1)
        check("download 完成（size+sha256 校验）", '"status":"downloaded"' in st, st[:300])
        check("下载的是新版包而非旧包", "AgentDash-Rust-r9.99.zip" in st, st[:300])
        call("/api/update/install", "POST")
        marker = os.path.join(inst, "launched.txt")
        ok = False
        for _ in range(200):
            if os.path.isfile(marker):
                ok = True
                break
            time.sleep(0.1)
        check("install 拉起旧目录启动器", ok)
        check("install 就地覆盖：VERSION=r9.99",
              open(os.path.join(inst, "VERSION"), encoding="utf-8").read().strip() == "r9.99")
        check("install 就地覆盖：dashboard/index.html 为新版",
              open(os.path.join(inst_dash, "index.html"), encoding="utf-8").read() == "<html>new</html>")
        after = {p: sha(p) for p in (apps_p, lic_p, wk_p)}
        check("apps.json 哈希不变", before[apps_p] == after[apps_p])
        check("license_state.json 哈希不变", before[lic_p] == after[lic_p])
        check("window-keeper.json 哈希不变", before[wk_p] == after[wk_p])
        check("不再创建新版本目录", not os.path.isdir(os.path.join(inst, "AgentDash-Rust-r9.99")))
        time.sleep(0.6)
        stage_left = [n for n in os.listdir(td) if n.startswith("AgentDash-Rust-stage-")]
        check("临时 stage 目录已清理", not stage_left, str(stage_left))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close()
        errf.close()
        srv.shutdown()


def main():
    global OK, FAIL
    print("== r0.44 update detection stale-state + explicit confirm flow ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION == r0.44", digits.isdigit() and int(digits) == 44, rv)
    check("CHANGELOG 已记 r0.44", "## r0.44" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.44", "### r0.44" in text(os.path.join(RUST, "SPEC.md")))

    usrc = text(UPD)
    check("reset_download_state_fields 存在", "fn reset_download_state_fields(" in usrc)
    check("check 两个分支都清零旧下载状态",
          usrc.count("reset_download_state_fields(&mut fields);") >= 2,
          str(usrc.count("reset_download_state_fields(&mut fields);")))
    check("单测 check_resets_stale_download_fields 存在",
          "fn check_resets_stale_download_fields()" in usrc)
    check("未改校验/安装链（manifest_valid/staged_path 仍在）",
          "fn manifest_valid(" in usrc and "fn staged_path(" in usrc)

    idx = text(INDEX)
    check("更新按钮在 available/downloaded/error 都显示",
          "s.status === 'available' || s.status === 'downloaded' || s.status === 'error'" in idx)
    check("beginUpdateFlow 存在且在 check 发现新版时调用",
          "async function beginUpdateFlow()" in idx and "if (c && c.has_update) beginUpdateFlow();" in idx)
    check("下载/安装两次确认，绝不静默安装",
          idx.count("confirm(T('upd_confirm_download'") >= 1 and
          idx.count("confirm(T('upd_confirm_install'") >= 2)
    check("旧的单按钮内联逻辑已移除", "if (s.status === 'downloaded') {" in idx and
          "await postUpdate('/api/update/download');\n      renderUpdate();\n    }" not in idx)

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))

    # 隐私：真兑换码前缀 + 内网 IP + 绝对路径（交付件红线）
    scan_files = [UPD, INDEX, os.path.join(RUST, "CHANGELOG.md"),
                  os.path.join(RUST, "SPEC.md"), ROOT + "/RELEASE.md"]
    blob = "\n".join(text(p) for p in scan_files if os.path.isfile(p))
    # 文档里的 AGENTDASH-XXXX- 与 192.168.1.1 是项目白名单占位（见 RELEASE.md），不算敏感。
    codes = [m.group(0) for m in re.finditer(r"AGENTDASH-[A-Z0-9]{4}-", blob)
             if "XXXX" not in m.group(0)]
    ips = [m.group(0) for m in re.finditer(
        r"\b10\.\d+\.\d+\.\d+\b|\b192\.168\.\d+\.\d+\b", blob)
        if m.group(0) != "192.168.1.1"]
    check("敏感扫描：无真兑换码", not codes, str(codes[:3]))
    check("敏感扫描：无内网 IP", not ips, str(ips[:3]))

    if "--skip-cargo-tests" not in sys.argv:
        r = subprocess.run(["cargo", "test", "--manifest-path",
                            os.path.join(RUST, "Cargo.toml"), "--", "--test-threads=1"],
                           cwd=ROOT, text=True, capture_output=True, timeout=600)
        m = re.search(r"test result: ok\. (\d+) passed", r.stdout)
        passed = int(m.group(1)) if m else 0
        check("cargo test >= 141 passed", r.returncode == 0 and passed >= 141,
              "rc=%s passed=%s" % (r.returncode, passed))

    stale_state_e2e()
    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
