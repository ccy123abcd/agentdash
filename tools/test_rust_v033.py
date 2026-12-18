# -*- coding: utf-8 -*-
"""r0.33 闸门：Rust 说明页中文乱码修复。

- 源码：Rust 给 Python 渲染子进程设 PYTHONIOENCODING=utf-8；
  package_rust.py 内嵌 render_page.py 把 stdout reconfigure 成 utf-8。
- 隔离实例：用刚编译的 exe + 仓库 dashboard/run-time Python 起独立端口，
  验证 /setup /desktop /homescreen 三页返回无 U+FFFD、中文可读，
  且主看板 / 与 /api/i18n 不受影响。绝不碰正在跑的 18865 服务。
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
PY = os.path.join(ROOT, "runtime", "python", "python.exe")
DASH_SRC = os.path.join(ROOT, "dashboard")
TOOLS = os.path.join(RUST, "tools")

PASS = []
FAIL = []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


def text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def fetch(base, path):
    r = urllib.request.urlopen(base + path, timeout=8)
    return r.status, r.headers.get("Content-Type", ""), r.read()


def main():
    if not os.path.isfile(EXE):
        print("EXE missing: " + EXE)
        return 2

    # ---- 源码结构 ----
    pages = text(os.path.join(RUST, "src", "pages.rs"))
    check("pages.rs 给子进程设 PYTHONIOENCODING=utf-8",
          '.env("PYTHONIOENCODING", "utf-8")' in pages)
    pkg = text(os.path.join(TOOLS, "package_rust.py"))
    check("package_rust.py 内嵌渲染桥 stdout 固定 UTF-8",
          'sys.stdout.reconfigure(encoding="utf-8")' in pkg)

    # ---- 隔离实例：复刻打包后的 dashboard 目录 ----
    td = tempfile.mkdtemp(prefix="agentdash-v033-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    for name in ("index.html", "desktop_page.py", "setup_page.py",
                 "homescreen_page.py", "i18n.py", "update_check.py"):
        src = os.path.join(DASH_SRC, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dash, name))
    # 用打包脚本内嵌的渲染桥（r0.33 修正版）写 render_page.py
    sys.path.insert(0, TOOLS)
    import importlib
    pkgmod = importlib.import_module("package_rust")
    with open(os.path.join(dash, "render_page.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(pkgmod.RENDER_PAGE_PY)
    token = "k" * 32
    apps = os.path.join(dash, "apps.json")
    with open(apps, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh"}, f)
    port = free_tcp()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(free_tcp()),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "u.json"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps,
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_PYTHON": PY,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_ZOOMCAM", "AGENTDASH_RUST_INTENT"):
        env.pop(k, None)
    errf = open(os.path.join(td, "err.log"), "wb")
    outf = open(os.path.join(td, "out.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env,
                         stdout=outf, stderr=errf)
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
        check("隔离实例已启动", up)
        if not up:
            errf.flush()
            print(open(os.path.join(td, "err.log"), "rb").read()[:600])
            return 1

        expect = {
            "/desktop": "AgentDash 灵枢",
            "/setup": "打开看板",
            "/homescreen": "添加到",
        }
        for path, needle in expect.items():
            try:
                status, ct, body = fetch(base, path)
            except Exception as e:
                check(path + " 可访问", False, e)
                continue
            check(path + " 返回 200", status == 200, status)
            check(path + " content-type 带 utf-8", "utf-8" in ct.lower(), ct)
            check(path + " 无 U+FFFD 替换字符", b"\xef\xbf\xbd" not in body,
                  "count=%d" % body.count(b"\xef\xbf\xbd"))
            s = body.decode("utf-8", "replace")
            check(path + " 中文可读(" + needle + ")", needle in s, s[:140])

        # ---- 不误伤 ----
        try:
            status, ct, body = fetch(base, "/")
            check("主看板 / 无替换字符", b"\xef\xbf\xbd" not in body)
            check("主看板 / 正常注入 STR", b"try { STR = {\"" in body)
            status, ct, body = fetch(base, "/api/i18n?lang=zh")
            check("i18n 中文正常", "连接中".encode("utf-8") in body)
        except Exception as e:
            check("主看板/i18n 不受影响", False, e)
    finally:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
        try:
            outf.close()
            errf.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)

    print("\n%d PASS / %d FAIL" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
