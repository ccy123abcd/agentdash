# -*- coding: utf-8 -*-
"""Rust r0.11 闸门：/api/stats.top 必须是数组，不能让共用前端 renderStatus 抛异常。

事故来源：r0.10 实机/无头浏览器都出现页面每 ~5 秒 reload（AgentDashNet: offline() from page）。
定位到 api_stats() 把 "top" 写成字面量 {}，而 dashboard/index.html 的 renderStatus()
用 (d.top || []).slice(...)；{} 是真值，.slice 不存在 → tick() catch → setOnline(false)
连续两次 → AgentDash.offline() → WebView 重载 → 死循环。摄像头「开」按钮因此永远没机会稳定工作。

本闸门：
  · 静态锁住 "top":[]，禁止回退成 "top":{{}}；
  · 在隔离端口真起 Rust，读 /api/stats，确认前端当数组用的字段全是 list；
  · 不碰用户正在跑的 18865/8868/8869，也不要求 Python 生产服务开或关，只比对前后状态；
  · 改动文件隐私扫描零命中。
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
HTTP_PORT = 19997
DISCOVER_PORT = 19998
FAKE_TOKEN = "gate-r011-token"
PY_PORTS = (8865, 8868, 8869)
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def port_open(port):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def http(path):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (HTTP_PORT, path),
        headers={"X-Token": FAKE_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def wait_until(fn, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.11 /api/stats 数组类型闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.11", bool(m) and int(m.group(1)) >= 11, ver)

    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    front = open(os.path.join(ROOT, "dashboard", "index.html"), encoding="utf-8").read()
    # r0.17：top 改由 hardware::top_json 真实采集，仍是数组；禁止回退成字面量 {{}} 占位
    chk('api_stats 的 top 来自 top_json（数组）',
        'hardware::top_json' in api and r'\"top\":{}' in api)
    chk('没有回退成字面量 "top":{{}}', r'\"top\":{{}}' not in api)
    chk("前端仍按数组消费 d.top", "(d.top || []).slice" in front)

    py_before = {p: port_open(p) for p in PY_PORTS}

    with tempfile.TemporaryDirectory(prefix="agentdash-r011-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>r011 gate</body>")
        json.dump({"token": FAKE_TOKEN}, open(os.path.join(dash, "apps.json"), "w", encoding="utf-8"))

        env = dict(os.environ)
        env.update({
            "AGENTDASH_RUST_PORT": str(HTTP_PORT),
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_DISCOVER_PORT": str(DISCOVER_PORT),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_RUST_SINK": "off",
            "AGENTDASH_RUST_BRIDGE": "0",
        })
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))
            st, body = http("/api/stats")
            chk("/api/stats 返回 200", st == 200, body[:120])
            if st != 200:
                summary()
                return
            d = json.loads(body)
            for key in ("top", "proc_top5", "procs", "net", "disk", "apps"):
                chk("/api/stats.%s 是数组（前端 .slice 不会炸）" % key,
                    isinstance(d.get(key), list), type(d.get(key)).__name__)
            chk('/api/stats.top 不再是可真值对象 {}', d.get("top") != {}, repr(d.get("top")))
            bad = urllib.request.Request(
                "http://127.0.0.1:%d/api/stats" % HTTP_PORT,
                headers={"X-Token": "wrong-token"})
            try:
                urllib.request.urlopen(bad, timeout=3)
                bad_code = 200
            except urllib.error.HTTPError as e:
                bad_code = e.code
            chk("鉴权仍生效：错误 token 403", bad_code == 403, str(bad_code))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            log.close()
            time.sleep(0.2)

    py_after = {p: port_open(p) for p in PY_PORTS}
    chk("Python 三端口状态未被闸门改变", py_before == py_after,
        "before=%s after=%s" % (py_before, py_after))

    scan_files = [
        os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run(
        [PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-200:] + scan.stderr[-200:])
    summary()


if __name__ == "__main__":
    main()
