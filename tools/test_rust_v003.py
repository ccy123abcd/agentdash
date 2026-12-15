# -*- coding: utf-8 -*-
"""Rust r0.03 闸门：桥协议 + 收流状态 + 独立端口隔离。

用 Python 模拟现有 APK 的 TCP 协议（AGENTAUTH + 4 字节大端长度），
验证 Rust 桥能在自己的 18868/18869 对应测试端口收下 cam/mic，
HTTP 状态与取帧接口能回读；Python 生产版 8868/8869/8865 一律不碰。
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
HTTP_PORT = 19967
CAM_PORT = 19968
MIC_PORT = 19969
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


def http(path, token=None, query=None, raw=False):
    url = BASE + path
    if query:
        url += "?" + query
    headers = {"X-Token": token} if token else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            data = r.read()
            return r.status, (data if raw else data.decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        data = e.read()
        return e.code, (data if raw else data.decode("utf-8", "replace"))


def fake_jpeg():
    v = bytearray([0xFF, 0xD8, 0xFF, 0xC0, 0, 17, 8])
    v.extend(struct.pack(">HH", 240, 800))   # h=240, w=800
    v.append(1)
    v.extend([0xFF, 0xD9])
    return bytes(v)


def send_packet(sock, payload):
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def wait_until(fn, seconds=2.0):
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
    print("=== Rust r0.03 桥协议闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary()
        return
    chk("可执行文件存在", True)

    src = open(os.path.join(RUST, "src", "bridge_service.rs"), encoding="utf-8").read()
    cfg = open(os.path.join(RUST, "src", "config.rs"), encoding="utf-8").read()
    chk("握手按现有协议 AGENTAUTH", "AGENTAUTH" in open(
        os.path.join(RUST, "src", "bridge.rs"), encoding="utf-8").read())
    chk("桥端口与 Python 8868/8869 错开",
        "DEFAULT_CAM_PORT: u16 = 18868" in cfg
        and "DEFAULT_MIC_PORT: u16 = 18869" in cfg
        and "AGENTDASH_RUST_CAM_PORT" in cfg
        and "AGENTDASH_RUST_MIC_PORT" in cfg
        and "bind((\"0.0.0.0\", 8868" not in src
        and "bind((\"0.0.0.0\", 8869" not in src)
    chk("默认关闭桥服务（显式开关）", 'AGENTDASH_RUST_BRIDGE' in src and '!= Some("1")' in src)
    chk("声卡状态真实回读（不冒充完成）",
        "rust_capture_only" in src and "sink_ok" in src and "sink_frames" in src)

    token_cfg = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8"))
    token = token_cfg.get("token", "")
    chk("读到本机 token（非空）", bool(token))

    env = dict(os.environ)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env["AGENTDASH_RUST_PORT"] = str(HTTP_PORT)
    env["AGENTDASH_RUST_CAM_PORT"] = str(CAM_PORT)
    env["AGENTDASH_RUST_MIC_PORT"] = str(MIC_PORT)
    env["AGENTDASH_RUST_BRIDGE"] = "1"
    # 生产麦正在推 VB-CABLE，闸门只验协议/队列，不往用户声卡里灌测试音。
    env["AGENTDASH_RUST_SINK"] = "off"
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cam_sock = None
    mic_sock = None
    try:
        ready = wait_until(lambda: http("/api/ping")[0] == 200, 5)
        chk("Rust 服务 + 桥监听就绪", ready)
        if not ready:
            summary()
            return

        # 未推流时明确离线
        s, body = http("/api/cam/status", token=token)
        d = json.loads(body) if s == 200 else {}
        chk("初始 cam/status 离线", s == 200 and d.get("on") is False, body[:120])

        # 模拟摄像头 APK：认证 → 4 字节长度 + JPEG
        jpeg = fake_jpeg()
        cam_sock = socket.create_connection(("127.0.0.1", CAM_PORT), timeout=5)
        cam_sock.sendall(("AGENTAUTH " + token + "\n").encode("utf-8"))
        send_packet(cam_sock, jpeg)
        chk("cam 推流后 status 点亮", wait_until(lambda:
            json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0) >= 1))
        s, body = http("/api/cam/status", token=token)
        d = json.loads(body)
        chk("cam 帧尺寸解析正确", d.get("w") == 800 and d.get("h") == 240, body[:180])
        s, data = http("/api/cam/frame.jpg", token=token, raw=True)
        chk("/api/cam/frame.jpg 能取到原帧", s == 200 and data == jpeg,
            "status=%s bytes=%d" % (s, len(data)))

        # 模拟麦克风 APK：认证 → 20 字节头 → 4 字节长度 + PCM
        head = bytearray(b"AGENTMIC")
        head.extend(struct.pack(">I", 48000))
        head.extend(bytes([0, 1]))
        head.extend(struct.pack(">H", 16))
        head.extend(struct.pack(">I", 20))
        pcm = b"".join(struct.pack("<h", 1000) for _ in range(160))
        mic_sock = socket.create_connection(("127.0.0.1", MIC_PORT), timeout=5)
        mic_sock.sendall(("AGENTAUTH " + token + "\n").encode("utf-8"))
        mic_sock.sendall(bytes(head))
        send_packet(mic_sock, pcm)
        chk("mic 推流后 status 点亮", wait_until(lambda:
            json.loads(http("/api/mic/status", token=token)[1]).get("frames", 0) >= 1))
        s, body = http("/api/mic/status", token=token)
        d = json.loads(body)
        chk("mic 采样率/位宽对齐 APK", d.get("rate") == 48000 and d.get("bits") == 16,
            body[:180])
        chk("mic 电平真实且诚实标注无声卡", d.get("level", 0) > 0
            and d.get("sink") == "rust_capture_only" and d.get("sink_ok") is False,
            body[:180])

        # 错误 token 必须被拒：状态不应再涨
        before = json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0)
        bad = socket.create_connection(("127.0.0.1", CAM_PORT), timeout=5)
        bad.sendall(("AGENTAUTH definitely_wrong\n").encode("utf-8"))
        send_packet(bad, jpeg)
        time.sleep(0.3)
        after = json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0)
        bad.close()
        chk("错误 token 不进帧", before == after, "before=%s after=%s" % (before, after))

        # 并行隔离：Rust 闸门不能改变 Python 端口状态。
        # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
        # 也不允许 Rust 抢占/顶掉它。
        for port in (8865, 8868, 8869):
            now = py_port_open(port)
            chk("Python 版 %d 状态未被 Rust 改变" % port,
                now == PY_PORTS_BEFORE[port],
                "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))
    finally:
        for s in (cam_sock, mic_sock):
            try:
                if s:
                    s.close()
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
