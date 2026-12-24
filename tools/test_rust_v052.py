#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.52 闸门：修 Rust 线 /api/icon 404（快捷方式只显示首字没图标）。

验证：
  1) rust/VERSION >= r0.52 / CHANGELOG / SPEC / RELEASE 已记；
  2) hardware.rs 有 url_decode + 单测；api.rs /api/icon 先解码 p 再 icon_png；
     icon.rs 有 ANSI/GBK lnk 扫描（acp_to_string / MultiByteToWideChar）+ 单测；
  3) 隔离实例 /api/icon e2e：
     - 带 %XX 编码的中文文件名 ico → 200 image/png（证明 percent-decode 生效）
     - exe（notepad.exe）→ 200 image/png
     - 合成 ANSI 路径 .lnk（C:\\Windows\\System32\\notepad.exe）→ 200 image/png
     - 不存在路径 → 404 no icon；缺 p → 404 not found
  4) 若 r0.52 zip 已打，复核包内 VERSION / exe 一致 / 隐私扫描零命中。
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
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.52.zip")
API = os.path.join(RUST, "src", "api.rs")
HW = os.path.join(RUST, "src", "hardware.rs")
ICON = os.path.join(RUST, "src", "icon.rs")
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
    td = tempfile.mkdtemp(prefix="agentdash-v052-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    token = "v052" + "d" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(os.path.join(ROOT, "dashboard", "index.html"), os.path.join(dash, "index.html"))
    ico_src = os.path.join(ROOT, "dashboard", "agent.ico")
    ico_cjk = os.path.join(dash, "图标测试.ico")
    shutil.copyfile(ico_src, ico_cjk)
    fake_lnk = os.path.join(dash, "zz-ansi.lnk")
    with open(fake_lnk, "wb") as f:
        f.write(b"\x00\x01junk\x00C:\\Windows\\System32\\notepad.exe\x00\xff")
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

    def get(path):
        req = urllib.request.Request(base + path, headers={"X-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, "", e.read()

    def icon(path):
        return get("/api/icon?p=" + urllib.parse.quote(path) + "&k=" + token)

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

        st, ct, b = icon(ico_cjk)
        check("中文路径 ico（%XX 编码）→ 200 image/png",
              st == 200 and ct.startswith("image/png") and b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) > 1000,
              "st=%s ct=%s len=%s" % (st, ct, len(b)))

        st, ct, b = icon(r"C:/Windows/explorer.exe")
        check("exe → 200 image/png",
              st == 200 and ct.startswith("image/png") and b[:4] == b"\x89PNG",
              "st=%s len=%s" % (st, len(b)))

        st, ct, b = icon(fake_lnk)
        check("合成 ANSI 路径 .lnk → 200 image/png",
              st == 200 and ct.startswith("image/png") and b[:4] == b"\x89PNG",
              "st=%s len=%s" % (st, len(b)))

        st, _, b = icon(os.path.join(td, "no-such-file.lnk"))
        check("不存在路径 → 404 no icon",
              st == 404 and b"no icon" in b, "st=%s body=%s" % (st, b[:80]))

        st, _, b = get("/api/icon")
        check("缺 p → 404 not found", st == 404 and b"not found" in b, "st=%s body=%s" % (st, b[:80]))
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
        print("INFO r0.52 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.52/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.52", ver == "r0.52", ver)
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.52 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.52 icon 404 fix (query decode + ANSI lnk) ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.52", digits.isdigit() and int(digits) >= 52, rv)
    check("CHANGELOG 已记 r0.52", "## r0.52" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.52", "### r0.52" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.52", "test_rust_v052.py" in text(os.path.join(ROOT, "RELEASE.md")))

    hw = text(HW)
    check("hardware.rs 新增 url_decode 与单测",
          "pub fn url_decode(s: &str) -> String" in hw
          and "fn url_decode_restores_quote_url_output()" in hw
          and "from_utf8_lossy" in hw)
    ap = text(API)
    seg = ap[ap.find('"/api/icon"'):ap.find('"/api/icon"') + 500]
    check("api.rs /api/icon 先 url_decode 再 icon_png",
          "crate::hardware::url_decode(p_raw)" in seg and "crate::icon::icon_png(&p)" in seg,
          seg[:200])
    ic = text(ICON)
    check("icon.rs lnk 扫描含 ANSI/GBK 分支 + 单测",
          "fn acp_to_string(" in ic and "MultiByteToWideChar" in ic
          and "fn lnk_scan_finds_ansi_exe_path()" in ic)
    check("icon.rs 取图标前把正斜杠转反斜杠（Win32 API 要求）",
          'let win = path.replace(' in ic and "icon_from_path(&win, size)" in ic
          and "shell_icon(&win)" in ic)

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_isolated()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
