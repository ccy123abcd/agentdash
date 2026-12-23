#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.49 闸门：更新三档模式（手动/自动下载/全自动）+ 一次确认静默安装；托盘更新行改为打开看板。

验证：
  1) rust/VERSION >= r0.49 / CHANGELOG / SPEC / RELEASE 已记；
  2) updater.rs 三档 update_mode、full 模式下载完自动 install、download 不自动 install；
  3) tray.rs update_click 只打开看板、不再发托盘气泡；
  4) config_store.rs update_mode clamp + 同步 auto_update；
  5) index.html 三档控件、一次确认（upd_confirm_update）、不再二次确认；
  6) i18n parity 四项空 + 新键双语 + 资产表一致；
  7) 隔离实例 e2e：manual 不联网；download 只下载不安装；full 自动下载并安装（就地覆盖 + 运行态哈希不变 + 拉起启动器）；
     /api/config 回读 update_mode 与 clamp；
  8) 若 r0.49 zip 已打，复核包内 VERSION / 前端 / i18n / 资产表 / exe 一致 + 隐私扫描零命中。
说明：cargo test 在收尾单独串行跑；本闸门默认不重复跑。
"""
import hashlib
import http.server
import json
import os
import shutil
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
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.49.zip")
UPD = os.path.join(RUST, "src", "updater.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
CFG = os.path.join(RUST, "src", "config_store.rs")
INDEX = os.path.join(DASH, "index.html")
I18N = os.path.join(DASH, "i18n.py")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0

NEW_KEYS = ("set_update_mode", "upd_mode_manual", "upd_mode_download", "upd_mode_full",
            "set_update_mode_hint", "upd_confirm_update")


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


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def run_mode(mode, expect):
    """隔离实例：按 update_mode 启动，返回 (ok_list, detail)。"""
    td = tempfile.mkdtemp(prefix="agentdash-v049-%s-" % mode)
    inst = os.path.join(td, "install")
    dash = os.path.join(inst, "dashboard")
    os.makedirs(dash)
    token = ("v049" + mode).ljust(32, "x")[:32]
    apps_p = os.path.join(dash, "apps.json")
    lic_p = os.path.join(dash, "license_state.json")
    wk_p = os.path.join(inst, "window-keeper.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": mode}, f)
    with open(lic_p, "w", encoding="utf-8") as f:
        f.write('{"pro":true,"trial_start":1}')
    with open(wk_p, "w", encoding="utf-8") as f:
        f.write('{"apps":[{"process":"brave","x":1,"y":2,"w":300,"h":200}]}')
    with open(os.path.join(dash, "index.html"), "w", encoding="utf-8") as f:
        f.write("<html>old</html>")
    with open(os.path.join(inst, "VERSION"), "w", encoding="utf-8") as f:
        f.write("r9.98")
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
    mport = free_port()
    manifest = {
        "version": "r9.99", "filename": "AgentDash-Rust-r9.99.zip",
        "size": len(zbytes), "sha256": hashlib.sha256(zbytes).hexdigest(),
        "download_url": "http://127.0.0.1:%d/AgentDash-Rust-r9.99.zip" % mport,
        "note": "e2e",
    }
    hits = {"manifest": 0, "zip": 0}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/manifest.json":
                hits["manifest"] += 1
                body = json.dumps(manifest).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/AgentDash-Rust-r9.99.zip":
                hits["zip"] += 1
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
    port, dport = free_port(), free_port()
    state_p = os.path.join(td, "update-state.json")
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_RUST_UPDATE_TEST": "1",
        "AGENTDASH_RUST_UPDATE_MANIFEST": "http://127.0.0.1:%d/manifest.json" % mport,
        "AGENTDASH_RUST_UPDATE_STATE": state_p,
        "AGENTDASH_RUST_UPDATE_TEST_ROOT": inst,
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT"):
        env.pop(k, None)
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port

    def call(path, method="GET", body=None):
        data = None if body is None else json.dumps(body).encode()
        hdr = {"X-Token": token, "Content-Type": "application/json"}
        req = urllib.request.Request(base + path, method=method, data=data, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(120):
            try:
                if call("/api/ping")[0] == 200:
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("[%s] 隔离服务启动" % mode, up)
        if not up:
            return
        marker = os.path.join(inst, "launched.txt")
        ver_p = os.path.join(inst, "VERSION")
        if mode == "manual":
            time.sleep(3.0)
            st = call("/api/update/status")[1]
            check("[manual] 不后台联网检查（manifest 请求 0 次）", hits["manifest"] == 0,
                  "hits=%s st=%s" % (hits, st[:160]))
            check("[manual] 未下载未安装", hits["zip"] == 0 and not os.path.exists(marker)
                  and open(ver_p, encoding="utf-8").read().strip() == "r9.98")
            # 配置回读 + clamp + 同步 auto_update
            c0 = json.loads(call("/api/config")[1])
            check("[config] 默认/当前 update_mode=manual", c0.get("update_mode") == "manual",
                  str(c0.get("update_mode")))
            r = json.loads(call("/api/config", "POST", {"update_mode": "full"})[1])
            check("[config] POST update_mode=full 回包同步 auto_update=true",
                  r.get("update_mode") == "full" and r.get("auto_update") is True,
                  str((r.get("update_mode"), r.get("auto_update"))))
            c1 = json.loads(call("/api/config")[1])
            check("[config] GET 回读 update_mode=full",
                  c1.get("update_mode") == "full", str(c1.get("update_mode")))
            r = json.loads(call("/api/config", "POST", {"update_mode": "bogus"})[1])
            check("[config] 非法 update_mode 回落 manual 且 auto_update=false",
                  r.get("update_mode") == "manual" and r.get("auto_update") is False,
                  str((r.get("update_mode"), r.get("auto_update"))))
            r = json.loads(call("/api/config", "POST", {"auto_update": True})[1])
            check("[config] 旧键 auto_update=true 兼容映射 download",
                  r.get("update_mode") == "download", str(r.get("update_mode")))
            # 复位 manual，避免影响后续断言
            call("/api/config", "POST", {"update_mode": "manual"})
        elif mode == "download":
            st = ""
            for _ in range(150):
                st = call("/api/update/status")[1]
                if '"status":"downloaded"' in st or '"status":"error"' in st:
                    break
                time.sleep(0.1)
            check("[download] 后台自动检查并下载校验完成",
                  '"status":"downloaded"' in st and hits["manifest"] >= 1 and hits["zip"] == 1,
                  "hits=%s st=%s" % (hits, st[:200]))
            time.sleep(1.5)
            check("[download] 不自动安装（VERSION 仍 r9.98，未拉起启动器）",
                  not os.path.exists(marker)
                  and open(ver_p, encoding="utf-8").read().strip() == "r9.98")
        elif mode == "full":
            ok_inst = False
            for _ in range(200):
                if os.path.exists(marker) and open(ver_p, encoding="utf-8").read().strip() == "r9.99":
                    ok_inst = True
                    break
                time.sleep(0.1)
            check("[full] 后台自动下载并静默安装（VERSION=r9.99 + 拉起启动器）", ok_inst,
                  "hits=%s ver=%s marker=%s" % (hits, open(ver_p, encoding="utf-8").read().strip(),
                                                os.path.exists(marker)))
            if ok_inst:
                check("[full] 就地覆盖 dashboard/index.html",
                      open(os.path.join(dash, "index.html"), encoding="utf-8").read() == "<html>new</html>")
                after = {p: sha(p) for p in (apps_p, lic_p, wk_p)}
                check("[full] 运行态 apps.json / license_state.json / window-keeper.json 哈希不变",
                      before == after)
                check("[full] 不创建新版本目录",
                      not os.path.isdir(os.path.join(inst, "AgentDash-Rust-r9.99")))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close()
        errf.close()
        srv.shutdown()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    if not os.path.isfile(ZIP):
        print("INFO r0.49 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.49/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.49", ver == "r0.49", ver)
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端含三档更新方式与一次确认",
              all(k in html for k in ('data-mode="manual"', 'data-mode="download"', 'data-mode="full"',
                                      "upd_confirm_update", "upd_mode_full")))
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 含三档文案",
              "全自动" in i18n_raw and "Auto download" in i18n_raw and "立即更新" in i18n_raw)
        zh = json.loads(z.read(prefix + "assets/ui_zh.json").decode("utf-8"))
        en = json.loads(z.read(prefix + "assets/ui_en.json").decode("utf-8"))
        check("zip 内 ui_zh/ui_en 含新键", all(k in zh and k in en for k in NEW_KEYS))
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.49 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.49 rust update modes + silent install + tray update opens dashboard ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.49", digits.isdigit() and int(digits) >= 49, rv)
    check("CHANGELOG 已记 r0.49", "## r0.49" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.49", "### r0.49" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.49 红线", "test_rust_v049.py" in text(os.path.join(ROOT, "RELEASE.md")))

    up = text(UPD)
    check("updater.rs 三档 update_mode 且兼容旧 auto_update",
          all(k in up for k in ('"manual" | "download" | "full"', '"download".into()', '"manual".into()',
                                "pub fn update_mode()")))
    check("download_worker 在 full 模式下载完成后自动 install_json",
          "auto_install = update_mode() == \"full\"" in up
          and "if auto_install {\n        let _ = install_json();" in up)
    check("自动线程 60 秒轮询、每小时最多检查一次、download 不自动装",
          "Duration::from_secs(60)" in up and "checked_at != 0 && now().saturating_sub(checked_at) < 3600" in up
          and 'if status == "downloaded" {\n        if mode == "full" && !busy_now {' in up)
    check("单测 update_mode_reads_three_modes 存在", "fn update_mode_reads_three_modes()" in up)

    tr = text(TRAY)
    uc = tr[tr.find("fn update_click"):tr.find("fn wk_restore")]
    # 仅检查函数体里没有 notify；tr 全文可能还有内存/自动清理的 notify，不查全文
    check("托盘 update_click 只打开看板、不再发气泡",
          "open_dashboard()" in uc and "notify(" not in uc and "请到看板设置页更新" not in uc)

    cf = text(CFG)
    check("config_store 处理 update_mode 并同步 auto_update",
          'body.get("update_mode")' in cf and 'cfg.set("update_mode"' in cf
          and '("update_mode".to_string(), JVal::Str(update_mode))' in cf)
    check("单测 update_mode_clamped_and_syncs_legacy_bool 存在",
          "fn update_mode_clamped_and_syncs_legacy_bool()" in cf)

    html = text(INDEX)
    check("前端设置页三档更新方式（manual/download/full）",
          all(k in html for k in ('data-mode="manual"', 'data-mode="download"', 'data-mode="full"',
                                  'data-i18n="set_update_mode"', "data-i18n=\"upd_mode_full\"")))
    check("前端不再用旧 auto_update 布尔控件", 'data-auto="' not in html and "dataset.auto" not in html)
    flow = html[html.find("async function beginUpdateFlow"):html.find("function renderUpdate")]
    check("beginUpdateFlow 一次确认后直接下载并安装（不再二次确认）",
          "upd_confirm_update" in flow and flow.count("confirm(") == 2
          and flow.count("upd_confirm_install") == 1 and "postUpdate('/api/update/install')" in flow)
    check("前端保存 update_mode 并同步回读",
          "saveCfg({update_mode: CFG.update_mode})" in html
          and "if (j.update_mode !== undefined) CFG.update_mode = j.update_mode;" in html)

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    zh_assets = json.loads(text(UI_ZH))
    en_assets = json.loads(text(UI_EN))
    for k in NEW_KEYS:
        check("新键双语齐全: " + k,
              k in i18n.UI_ZH and k in i18n.UI_EN and k in zh_assets and k in en_assets)
        if k in zh_assets and k in i18n.UI_ZH:
            check("资产表与 i18n.py 一致: " + k,
                  zh_assets[k] == i18n.UI_ZH[k] and en_assets[k] == i18n.UI_EN[k])
    check("按钮改「立即更新 / Update now」",
          i18n.UI_ZH["set_install_update"] == "立即更新" and i18n.UI_EN["set_install_update"] == "Update now")

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_mode("manual", None)
        run_mode("download", None)
        run_mode("full", None)
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
