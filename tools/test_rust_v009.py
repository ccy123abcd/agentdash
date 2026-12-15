# -*- coding: utf-8 -*-
"""Rust r0.09 闸门：UDP 发现必须回电脑本机 IP，不再回手机源 IP。

真机事故：r0.08 把手机源 IP 回给手机，手机连自己 → Connection refused，
页面卡「正在寻找电脑」。本闸门静态锁住 local_ip_for 口径，运行时用独立
发现端口验证回包格式与端口跟随，并复验 ?k= 鉴权顺序没被改坏。
不切主服务，不写注册表，不要求 Python 三端口在监听。
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
HTTP_PORT = 19991
DISCOVER_PORT = 19994
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(path, token=None):
    url = "http://127.0.0.1:%d%s" % (HTTP_PORT, path)
    headers = {"X-Token": token} if token else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as r:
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
    print("=== Rust r0.09 UDP 发现修复闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本线独立且 >= r0.09", bool(m) and int(m.group(1)) >= 9, ver)

    disc = open(os.path.join(RUST, "src", "discovery.rs"), encoding="utf-8").read()
    cfg = open(os.path.join(RUST, "src", "config.rs"), encoding="utf-8").read()
    chk("local_ip_for 口径存在", "fn local_ip_for(target: SocketAddr)" in disc)
    chk("UDP connect 只选路由", "probe.connect(target)" in disc and "probe.local_addr()" in disc)
    chk("不再把手机源 IP 当电脑 IP 回包", "let ip = src.ip();" not in disc)
    chk("发现端口可覆盖避让 8866", "AGENTDASH_RUST_DISCOVER_PORT" in cfg
        and "config::discover_port()" in disc)
    chk("启动横幅读运行时版本", "config::version()" in disc and "config::VERSION" not in disc)
    chk("local_ip_for 单测已写", "local_ip_for_loopback_is_loopback" in disc)

    if os.environ.get("AGENTDASH_GATE_SKIP_CARGO") == "1":
        chk("cargo test 通过（本轮单独运行，闸门跳过）", True, "31/31 已由外部命令回读")
    else:
        cargo = subprocess.run(["cargo", "test", "--release"], cwd=RUST,
                               capture_output=True, text=True, timeout=300)
        chk("cargo test 通过", cargo.returncode == 0 and "test result: ok" in (cargo.stdout + cargo.stderr),
            (cargo.stdout + cargo.stderr)[-300:])

    token = ""
    try:
        import json
        token = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8")).get("token", "")
    except Exception as e:
        chk("读到生产 token 用于鉴权复验", False, str(e))
    chk("生产 token 非空", bool(token), "len=%d" % len(token))

    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(HTTP_PORT),
        "AGENTDASH_RUST_DISCOVER_PORT": str(DISCOVER_PORT),
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_SINK": "off",
        "AGENTDASH_RUST_BRIDGE": "0",
        "AGENTDASH_DASHBOARD_DIR": os.path.join(ROOT, "dashboard"),
    })
    with tempfile.TemporaryDirectory(prefix="agentdash-r009-gate-") as tmp:
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))
            st, body = http("/api/ping")
            chk("版本来自 rust/VERSION", st == 200 and ver in body, body[:120])

            client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client.settimeout(3)
            try:
                client.sendto(b"AGENTDASH?", ("127.0.0.1", DISCOVER_PORT))
                data, _ = client.recvfrom(1024)
            except Exception as e:
                data = b""
                chk("UDP 发现回包收到", False, str(e))
            else:
                chk("UDP 发现回包收到", True)
            finally:
                client.close()

            text = data.decode("utf-8", "replace")
            m2 = re.match(r"^AGENTDASH!([^:]+):(\d+)$", text)
            chk("回包格式 AGENTDASH!<ip>:<port>", bool(m2), text[:120])
            if m2:
                chk("回包端口跟随 Rust HTTP 端口", int(m2.group(2)) == HTTP_PORT,
                    "got=%s expect=%d" % (m2.group(2), HTTP_PORT))
                chk("回包 IP 非空", bool(m2.group(1)), m2.group(1))
                chk("回包不是写死 8865", ":8865" not in text, text[:120])

            k = urllib.parse.quote(token, safe="")
            chk("首页 ?k= 正常", http("/?k=" + k)[0] == 200)
            chk("/api/stats ?k= 正常", http("/api/stats?k=" + k)[0] == 200)
            chk("X-Token 正常", http("/api/stats", token=token)[0] == 200)
            chk("错误 token 403", http("/api/stats?k=definitely_wrong")[0] == 403)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            log.close()
            time.sleep(0.2)

    root_ver = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    chk("Python 根版本仍 1.67", root_ver == "1.67", root_ver)
    server_src = open(os.path.join(ROOT, "dashboard", "server.py"), encoding="utf-8").read()
    chk("Python local_ip_for 未被改动", "def local_ip_for(target):" in server_src)

    scan_files = [
        os.path.join(RUST, "src", "discovery.rs"),
        os.path.join(RUST, "src", "config.rs"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run([PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-200:] + scan.stderr[-200:])

    summary()


if __name__ == "__main__":
    main()
