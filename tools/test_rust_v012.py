# -*- coding: utf-8 -*-
"""Rust r0.12 闸门：Rust 链的「链路状态」必须读真实网卡，不能空着显示离线。

事故来源：r0.11 真机主连接 rConnTx 为「已连接」，但左侧 riNet 一直「离线」。
根因是 Rust /api/net 与 /api/stats.health.net 都是占位空串，health.cam.link
还写死 "usb"（关摄像头时也是 usb），共用前端 paintRail() 拿不到网卡信息就落到离线。

本闸门：
  · 静态锁住 api.rs / bridge_service.rs 已接 netinfo，且占位空串已移除；
  · 隔离端口起 Rust，比对 /api/net 与 Python dashboard/netinfo.py 同一台机器的结果；
  · 校验 health.net / health.cam.link / cam.status.link / mic.status.link 口径；
  · 校验 top 等数组字段仍是数组、错误 token 仍 403、Python 三端口前后不变；
  · 改动文件隐私扫描零命中（源码/闸门里不许有开发机 IP）。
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
HTTP_PORT = 20001
DISCOVER_PORT = 20002
FAKE_TOKEN = "gate-r012-token"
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


def http(path, token=FAKE_TOKEN):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (HTTP_PORT, path),
        headers={"X-Token": token})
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


def python_netinfo():
    code = ("import json,sys;sys.path.insert(0,'dashboard');"
            "import netinfo;print(json.dumps(netinfo.info(),ensure_ascii=False))")
    r = subprocess.run([PYTHON, "-c", code], cwd=ROOT, capture_output=True,
                       text=True, timeout=30)
    if r.returncode != 0:
        return {}
    return json.loads(r.stdout.strip().splitlines()[-1])


def expected_link(ip, data):
    if not ip:
        return "other"
    subnet = ip.rsplit(".", 1)[0]
    for kind in ("usb", "wifi"):
        base = data.get(kind) or ""
        if base and subnet == base.rsplit(".", 1)[0]:
            return kind
    return "other"


def main():
    print("=== Rust r0.12 链路状态（netinfo）闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.12", bool(m) and int(m.group(1)) >= 12, ver)

    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    bridge = open(os.path.join(RUST, "src", "bridge_service.rs"), encoding="utf-8").read()
    netinfo_path = os.path.join(RUST, "src", "netinfo.rs")
    chk("netinfo.rs 存在", os.path.isfile(netinfo_path))
    chk("api_net 已接真实 netinfo", "fn api_net()" in api
        and api.count("crate::netinfo::info()") >= 2)
    chk("health.net 不再写空串", '\\\"net\\\":{{\\\"usb\\\":\\\"\\\",\\\"wifi\\\":\\\"\\\"}}' not in api)
    chk("health.cam.link 不再写死 usb", '\\\"cam\\\":{{\\\"on\\\":{},\\\"link\\\":\\\"usb\\\"' not in api)
    chk("cam/status 带 link 字段", "pub fn status_json" in bridge
        and '\\\"link\\\":{}' in bridge)
    chk("mic/status 带 link 字段", bridge.count('\\\"link\\\":{}') >= 2)

    py_before = {p: port_open(p) for p in PY_PORTS}
    py_net = python_netinfo()
    chk("Python 参考 netinfo 可读", isinstance(py_net.get("order"), list),
        "usb=%s wifi=%s" % (py_net.get("usb", ""), py_net.get("wifi", "")))

    with tempfile.TemporaryDirectory(prefix="agentdash-r012-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>r012 gate</body>")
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
            st, body = http("/api/net")
            chk("/api/net 返回 200", st == 200, body[:120])
            if st != 200:
                summary()
                return
            net = json.loads(body)
            chk("/api/net.usb 与 Python 一致", net.get("usb") == py_net.get("usb"),
                "rust=%s python=%s" % (net.get("usb"), py_net.get("usb")))
            chk("/api/net.wifi 与 Python 一致", net.get("wifi") == py_net.get("wifi"),
                "rust=%s python=%s" % (net.get("wifi"), py_net.get("wifi")))
            chk("/api/net.order 与 Python 一致", net.get("order") == py_net.get("order"),
                "rust=%s python=%s" % (net.get("order"), py_net.get("order")))
            chk("/api/net.hosts 是 order 的 CSV",
                net.get("hosts") == ",".join(net.get("order") or []), net.get("hosts", ""))

            st, body = http("/api/stats")
            chk("/api/stats 返回 200", st == 200, body[:120])
            if st != 200:
                summary()
                return
            d = json.loads(body)
            for key in ("top", "proc_top5", "procs", "net", "disk", "apps"):
                chk("/api/stats.%s 是数组" % key, isinstance(d.get(key), list),
                    type(d.get(key)).__name__)
            health = d.get("health") or {}
            chk("health.net 与 /api/net 一致",
                (health.get("net") or {}).get("usb") == net.get("usb")
                and (health.get("net") or {}).get("wifi") == net.get("wifi"),
                repr(health.get("net")))
            client = ((health.get("cam") or {}).get("client") or "")
            chk("health.cam.link 按客户端地址算",
                (health.get("cam") or {}).get("link") == expected_link(client, py_net),
                "client=%s link=%s" % (client, (health.get("cam") or {}).get("link")))

            for path in ("/api/cam/status", "/api/mic/status"):
                st, body = http(path)
                ok = st == 200 and "link" in json.loads(body)
                chk("%s 带 link 字段" % path, ok, body[:120])

            try:
                urllib.request.urlopen(urllib.request.Request(
                    "http://127.0.0.1:%d/api/stats" % HTTP_PORT,
                    headers={"X-Token": "wrong-token"}), timeout=3)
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
        os.path.join(RUST, "src", "bridge_service.rs"),
        os.path.join(RUST, "src", "main.rs"),
        netinfo_path,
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
