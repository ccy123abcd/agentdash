# -*- coding: utf-8 -*-
"""Rust r0.05 闸门：VB-CABLE 渲染链路（不灌测试音）。

生产麦克风正在往 VB-CABLE 推流，闸门**只发静音帧**：
验证 TCP → 鉴权 → 20 字节头 → PCM → cpal 输出流（sink_ok=true）+ 帧计数，
不往用户的转录软件里塞测试音。真实听感由用户后续自用验证，不冒充已验收。
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
HTTP_PORT = 19985
CAM_PORT = 19986
MIC_PORT = 19987
BASE = "http://127.0.0.1:%d" % HTTP_PORT

passed = [0]
failed = [0]


PY_PORTS_BEFORE = {}


def py_port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


for _p in (8865, 8868, 8869):
    PY_PORTS_BEFORE[_p] = py_port_open(_p)


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(path, token=None):
    headers = {"X-Token": token} if token else {}
    req = urllib.request.Request(BASE + path, headers=headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def wait_until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.05 VB-CABLE 渲染链路闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary()
        return
    chk("可执行文件存在", True)

    cargo = open(os.path.join(RUST, "Cargo.toml"), encoding="utf-8").read()
    sink_src = open(os.path.join(RUST, "src", "audio_sink.rs"), encoding="utf-8").read()
    svc = open(os.path.join(RUST, "src", "bridge_service.rs"), encoding="utf-8").read()
    chk("cpal 依赖已引入", "cpal" in cargo)
    chk("按 VB-CABLE 名称选设备", all(h in sink_src for h in ("virtual cable", "cable in", "vb-audio")))
    chk("Stream 由专用线程持有（非 Send 也不炸）",
        "rust-audio-sink" in sink_src and "keep_stream" in sink_src)
    chk("sink_ok / sink_frames 真实回读", "sink_frames" in svc and "sink_ok" in svc)

    prod_path = os.path.join(ROOT, "mic", "mic.status.json")
    prod_before = {}
    if os.path.isfile(prod_path):
        prod_before = json.load(open(prod_path, encoding="utf-8"))

    token = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8")).get("token", "")
    env = dict(os.environ)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env.update({
        "AGENTDASH_RUST_PORT": str(HTTP_PORT),
        "AGENTDASH_RUST_CAM_PORT": str(CAM_PORT),
        "AGENTDASH_RUST_MIC_PORT": str(MIC_PORT),
        "AGENTDASH_RUST_BRIDGE": "1",
        # 不设 AGENTDASH_RUST_SINK=off：本闸门就要真开 VB-CABLE 输出流。
    })
    env.pop("AGENTDASH_RUST_SINK", None)
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sock = None
    try:
        chk("服务就绪", wait_until(lambda: http("/api/ping").get("ok") is True, 6))

        head = bytearray(b"AGENTMIC")
        head.extend(struct.pack(">I", 48000))
        head.extend(bytes([0, 1]))
        head.extend(struct.pack(">H", 16))
        head.extend(struct.pack(">I", 20))
        silent = b"\x00\x00" * 960            # 20ms 静音帧，不污染用户转录
        sock = socket.create_connection(("127.0.0.1", MIC_PORT), timeout=5)
        sock.sendall(("AGENTAUTH " + token + "\n").encode("utf-8"))
        sock.sendall(bytes(head))
        for _ in range(40):
            sock.sendall(struct.pack(">I", len(silent)) + silent)
            time.sleep(0.02)

        ok = wait_until(lambda: http("/api/mic/status", token).get("sink_ok") is True)
        d = http("/api/mic/status", token)
        chk("VB-CABLE 输出流真的打开", ok, str(d)[:220])
        chk("sink 名字指向 VB-CABLE",
            "VB-Audio" in d.get("sink", "") or "CABLE" in d.get("sink", ""),
            d.get("sink", ""))
        chk("PCM 帧推进渲染队列", d.get("sink_frames", 0) > 0,
            "sink_frames=%s" % d.get("sink_frames"))
        chk("收流帧数同步", d.get("frames", 0) >= 40, "frames=%s" % d.get("frames"))

        stats = http("/api/stats", token)
        health = stats.get("health", {}).get("mic", {})
        chk("/api/stats.health.mic 同步 sink_ok", health.get("sink_ok") is True, str(health))

        # 生产麦不能被闸门打断或改状态
        prod_after = {}
        if os.path.isfile(prod_path):
            prod_after = json.load(open(prod_path, encoding="utf-8"))
        chk("生产麦仍在推流且来源未变",
            prod_before.get("on") is True and prod_after.get("on") is True
            and prod_before.get("client") == prod_after.get("client"),
            "%s -> %s" % (prod_before.get("client"), prod_after.get("client")))

        # 并行隔离：Rust 闸门不能改变 Python 端口状态。
        # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
        # 也不允许 Rust 抢占/顶掉它。
        for port in (8865, 8868, 8869):
            now = py_port_open(port)
            chk("Python 版 %d 状态未被 Rust 改变" % port,
                now == PY_PORTS_BEFORE[port],
                "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))
    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    summary()


if __name__ == "__main__":
    main()
