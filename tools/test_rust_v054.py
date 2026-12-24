#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.54 闸门：出厂默认看板排版对齐用户本机最美观的 8 块。

验证：
  1) 根 VERSION / rust/VERSION / APK versionName = r0.54，versionCode=173；
     CHANGELOG / SPEC / RELEASE 已记 r0.54；
  2) Rust config_store.rs 有 DEFAULT_BLOCKS（8 块用户排法），summary_of() 空配置回退到
     DEFAULT_BLOCKS，ALL_BLOCKS 仍为 13 块全量清单，单测 default_blocks_match_user_layout_when_unset；
  3) Python dashboard/server.py 有 DEFAULT_BLOCKS 且 BLOCKS 空配置回退到 DEFAULT_BLOCKS；
  4) 隔离 Rust 实例 e2e：
     - apps.json 无 blocks → GET /api/config 返回 8 块默认排版 + all_blocks 全量 13 块；
     - POST /api/config {blocks:[自定义]} → 回包与 GET 都反映自定义，all_blocks 不变；
     - POST /api/config {blocks:[]} → 拒绝（至少要留一个模块），不污染已存配置；
  5) 若 r0.54 zip 已打，复核包内 VERSION / exe 一致 / 隐私扫描零命中。
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.54.zip")
EXPECT = ["mem", "net", "top", "cpu", "gpu", "quad", "procs", "log"]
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


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run_isolated():
    td = tempfile.mkdtemp(prefix="agentdash-v054-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    token = "v054" + "d" * 28
    apps_p = os.path.join(dash, "apps.json")
    # 关键：不写 blocks，模拟全新安装
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(os.path.join(DASH, "index.html"), os.path.join(dash, "index.html"))
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_WK": "off",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT", "AGENTDASH_RUST_UPDATE_TEST"):
        env.pop(k, None)
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port

    def req(path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"X-Token": token}
        if data is not None:
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(base + path, data=data, headers=headers,
                                   method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(120):
            try:
                with urllib.request.urlopen(base + "/api/ping", timeout=2) as r:
                    if r.status == 200:
                        up = True
                        break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离服务启动", up)
        if not up:
            return

        st, j = req("/api/config")
        check("空配置 GET /api/config 返回 8 块默认排版",
              st == 200 and j.get("blocks") == EXPECT, str(j.get("blocks")))
        allb = j.get("all_blocks", []) if isinstance(j, dict) else []
        check("all_blocks 仍为 13 块全量清单（可自行加回）",
              len(allb) == 13 and all(x in allb for x in ("temp", "phone", "disk", "hw", "quota")),
              str(allb))

        custom = ["gpu", "mem", "log"]
        st, j = req("/api/config", {"blocks": custom})
        check("POST /api/config 自定义 blocks 生效",
              st == 200 and j.get("blocks") == custom, str(j.get("blocks")))
        st, j = req("/api/config")
        check("自定义 blocks 持久化（GET 回读一致）",
              st == 200 and j.get("blocks") == custom, str(j.get("blocks")))

        st, j = req("/api/config", {"blocks": []})
        check("POST /api/config {blocks:[]} 被拒绝（至少要留一个模块）",
              st != 200 and "至少要留一个模块" in str(j), "st=%s body=%s" % (st, j))
        st, j = req("/api/config")
        check("拒绝空 blocks 后已存配置未被污染",
              st == 200 and j.get("blocks") == custom, str(j.get("blocks")))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close()
        errf.close()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    if not os.path.isfile(ZIP):
        print("INFO r0.54 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.54/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.54", ver == "r0.54", ver)
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.54 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.54 default dashboard layout (8 blocks) ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    check("VERSION=r0.54", ver == "r0.54", ver)
    check("rust/VERSION=r0.54 与根 VERSION 同步", rver == "r0.54", rver)
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("manifest versionCode=173 / versionName=r0.54",
          'android:versionCode="173"' in man and 'android:versionName="r0.54"' in man)
    check("CHANGELOG 已记 r0.54", "## r0.54" in text(os.path.join(ROOT, "CHANGELOG.md")))
    check("rust/CHANGELOG 已记 r0.54", "## r0.54" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("rust/SPEC 已记 r0.54", "### r0.54" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.54", "test_rust_v054.py" in text(os.path.join(ROOT, "RELEASE.md")))

    cs = text(os.path.join(RUST, "src", "config_store.rs"))
    check("config_store.rs 有 DEFAULT_BLOCKS（用户 8 块排法）",
          'pub const DEFAULT_BLOCKS: &[&str] = &' in cs
          and '"mem", "net", "top", "cpu", "gpu", "quad", "procs", "log",' in cs)
    check("summary_of() 空配置回退到 DEFAULT_BLOCKS",
          "if saved_blocks.is_empty() {" in cs
          and "DEFAULT_BLOCKS.iter().map(|s| JVal::Str(s.to_string())).collect()" in cs)
    check("ALL_BLOCKS 仍为 13 块全量清单",
          '"mem", "net", "top", "cpu", "gpu", "temp", "phone", "disk",' in cs
          and '"quad", "procs", "log", "hw", "quota",' in cs)
    check("有单测 default_blocks_match_user_layout_when_unset",
          "fn default_blocks_match_user_layout_when_unset()" in cs)

    sv = text(os.path.join(DASH, "server.py"))
    check("server.py 有 DEFAULT_BLOCKS 且 BLOCKS 空配置回退到它",
          'DEFAULT_BLOCKS = ["mem", "net", "top", "cpu", "gpu", "quad", "procs", "log"]' in sv
          and 'BLOCKS = [b for b in (CONFIG.get("blocks") or DEFAULT_BLOCKS) if b in ALL_BLOCKS]' in sv)

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_isolated()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
