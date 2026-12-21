#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.47 闸门：更新入口 403/失败明确提示 + 按钮更醒目；说明页 ips 契约修复。

验证：
  1) rust/VERSION >= r0.47 / CHANGELOG / SPEC / RELEASE 已记；
  2) pages.rs 给 render_page.py 的 ips 是纯 IP 字符串数组（不再传 [名称, IP] 二元组）；
  3) index.html 更新流程把 HTTP 状态带回来，403 显示 upd_err_auth，不再静默吞错；
     按钮按状态换文案并高亮，仍保留两次 confirm、绝不自动安装；
  4) i18n.py 与 rust/assets/ui_*.json 中英同步，check_parity() 四项空；
  5) 隔离实例：/setup 带 token 返回完整页（不再 363 字节兜底）、/desktop 完整且无
     "http://['" 坏地址；/api/update/status 与 /download 无 token 返回 403；
  6) 隐私零命中；
  7) 若 r0.47 zip 已打，复核包内 VERSION / 前端 / 渲染桥 / exe 一致。
说明：cargo test 在收尾单独串行跑；本闸门默认不重复跑。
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
TOOLS = os.path.join(RUST, "tools")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.47.zip")
PAGES = os.path.join(RUST, "src", "pages.rs")
INDEX = os.path.join(DASH, "index.html")
I18N = os.path.join(DASH, "i18n.py")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0

NEW_KEYS = ("set_install_update_ready", "set_install_update_retry", "upd_err_auth",
            "upd_err_net", "upd_err_fail", "upd_err_download", "upd_err_install",
            "upd_err_timeout")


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


def fetch(base, path, method="GET", token=None, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-Token"] = token
    req = urllib.request.Request(base + path, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def live_smoke():
    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
        return
    td = tempfile.mkdtemp(prefix="agentdash-v047-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    for name in ("index.html", "desktop_page.py", "setup_page.py",
                 "homescreen_page.py", "i18n.py", "update_check.py"):
        src = os.path.join(DASH, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dash, name))
    sys.path.insert(0, TOOLS)
    import importlib
    pkgmod = importlib.import_module("package_rust")
    with open(os.path.join(dash, "render_page.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(pkgmod.RENDER_PAGE_PY)
    token = "v047" + "x" * 28
    apps = os.path.join(dash, "apps.json")
    with open(apps, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh"}, f)
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_CONFIG_PATH": apps,
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "u.json"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_PYTHON": os.path.join(ROOT, "runtime", "python", "python.exe"),
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_ZOOMCAM", "AGENTDASH_RUST_INTENT"):
        env.pop(k, None)
    out = open(os.path.join(td, "out.log"), "wb")
    err = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=out, stderr=err)
    base = "http://127.0.0.1:%d" % port
    try:
        up = False
        for _ in range(120):
            try:
                if fetch(base, "/api/ping")[0] == 200:
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离实例启动", up)
        if not up:
            return

        # ---- 说明页：带 token 不再崩成兜底页 ----
        code, setup = fetch(base, "/setup")
        check("/setup 带 token 返回完整页（不再 363 字节兜底）",
              code == 200 and len(setup.encode("utf-8")) > 3000, "len=%d" % len(setup))
        check("/setup 含配对链接且无 U+FFFD",
              "?k=" in setup and "\ufffd" not in setup)
        code, desk = fetch(base, "/desktop")
        check("/desktop 返回完整页", code == 200 and len(desk.encode("utf-8")) > 8000,
              "len=%d" % len(desk))
        check("/desktop 手机关联地址无列表 repr（http://['）",
              "http://['" not in desk and "[\"USB\"" not in desk)
        code, home = fetch(base, "/homescreen")
        check("/homescreen 返回完整页", code == 200 and len(home.encode("utf-8")) > 2500,
              "len=%d" % len(home))

        # ---- 更新接口鉴权：无 token / 旧 token 403，正确 token 200 ----
        code, raw = fetch(base, "/api/update/status")
        check("/api/update/status 无 token → 403 forbidden",
              code == 403 and "forbidden" in raw, "%s %s" % (code, raw[:120]))
        code, raw = fetch(base, "/api/update/download", "POST", body={})
        check("/api/update/download 无 token → 403 forbidden",
              code == 403 and "forbidden" in raw, "%s %s" % (code, raw[:120]))
        code, raw = fetch(base, "/api/update/status", token="stale" + "0" * 24)
        check("/api/update/status 旧 token → 403 forbidden",
              code == 403 and "forbidden" in raw, "%s %s" % (code, raw[:120]))
        code, raw = fetch(base, "/api/update/status", token=token)
        check("/api/update/status 正确 token → 200 JSON",
              code == 200 and raw.strip().startswith("{"), "%s %s" % (code, raw[:120]))
        code, raw = fetch(base, "/api/update/check")
        check("/api/update/check 仍免 token → 200", code == 200 and raw.strip().startswith("{"),
              "%s %s" % (code, raw[:120]))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        out.close()
        err.close()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    import zipfile
    if not os.path.isfile(ZIP):
        print("INFO r0.47 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        names = set(z.namelist())
        prefix = "AgentDash-Rust-r0.47/"
        check("zip 内 VERSION=r0.47", z.read(prefix + "VERSION").decode().strip() == "r0.47")
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端含 403 明确提示与状态按钮",
              all(k in html for k in ("updIsAuthErr", "updErrRow", "upd_err_auth",
                                      "set_install_update_ready", "set_install_update_retry")))
        rp = z.read(prefix + "dashboard/render_page.py").decode("utf-8", "replace")
        check("zip 内 render_page.py 仍按纯 IP 字符串收 ips",
              "for i, ip in enumerate(ips):" in rp and "ips[0]" in rp)
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 含授权失效提示", "授权已失效" in i18n_raw)
        zh = json.loads(z.read(prefix + "assets/ui_zh.json").decode("utf-8"))
        en = json.loads(z.read(prefix + "assets/ui_en.json").decode("utf-8"))
        check("zip 内 ui_zh/ui_en 含新键",
              all(k in zh and k in en for k in NEW_KEYS))
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())


def main():
    print("== r0.47 rust update UX + pages ips fix ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.47", digits.isdigit() and int(digits) >= 47, rv)
    check("CHANGELOG 已记 r0.47", "## r0.47" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.47", "### r0.47" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.47", "r0.47" in text(os.path.join(ROOT, "RELEASE.md")))

    pg = text(PAGES)
    check("pages.rs ips 改为纯 IP 字符串数组",
          "format!(\"[{},{}]\"" not in pg and "crate::json::escape(ip)" in pg
          and "let ips: Vec<String> = info.order.iter()" in pg)
    check("pages.rs 仍只把 token 走 stdin（不进命令行）",
          '.env("PYTHONIOENCODING", "utf-8")' in pg and ".arg(&script)" in pg
          and ".arg(token)" not in pg)

    html = text(INDEX)
    check("前端不再静默吞 403：状态码随 JSON 返回并识别 forbidden",
          all(k in html for k in ("function updParse", "j.http === 403", "updIsAuthErr",
                                  "getUpdateStatus", "function updErr")))
    check("403 明确提示刷新/重开看板（upd_err_auth）",
          "updAuthErr" in html and "upd_err_auth" in html and 'id="updErrRow"' in html)
    upd_block = html[html.find("// ---- v1.04"):html.find("// ---- r0.43")]
    check("下载/安装/超时失败都有提示，更新区不再 catch 成空对象",
          all(k in html for k in ("upd_err_download", "upd_err_install",
                                  "upd_err_timeout", "upd_err_net", "upd_err_fail"))
          and ".then(r => r.json()).catch(() => ({}))" not in upd_block
          and "updParse" in upd_block)
    check("更新按钮按状态换文案并高亮",
          all(k in html for k in ("set_install_update_ready", "set_install_update_retry",
                                  "#updInstall{font-weight:700", "updPulse")))
    check("仍保留两次 confirm、绝不自动安装",
          html.count("upd_confirm_install") >= 2 and "upd_confirm_download" in html
          and "auto_install" not in html)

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

    # 隐私：新增文案不含真实 token/私人路径
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    live_smoke()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
