# -*- coding: utf-8 -*-
"""Rust r0.06 闸门：摄像头 MJPEG 流（OBS 媒体源）。

用 Python 模拟现有 APK 的 cam 推流（AGENTAUTH + 4 字节大端长度 + JPEG），
验证 Rust 的 /api/cam.mjpg 能正确回：
  · multipart/x-mixed-replace; boundary=frame
  · 没有 Content-Length（长连接流）
  · 只在 seq 变化时推新帧，不重复旧帧
  · 错误 token 拿不到流
Python 生产版 8865/8868/8869 一律不碰，麦克风声卡也不碰。
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
HTTP_PORT = 19971
CAM_PORT = 19972
MIC_PORT = 19973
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


def http(path, token=None, query=None):
    url = BASE + path
    if query:
        url += "?" + query
    headers = {"X-Token": token} if token else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def fake_jpeg(w, h):
    v = bytearray([0xFF, 0xD8, 0xFF, 0xC0, 0, 17, 8])
    v.extend(struct.pack(">HH", h, w))   # h, w
    v.append(1)
    v.extend([0xFF, 0xD9])
    return bytes(v)


def send_packet(sock, payload):
    sock.sendall(struct.pack(">I", len(payload)) + payload)


def wait_until(fn, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def read_stream(token, jpeg1, jpeg2, cam_sock):
    """返回 (header, body)；收到第一帧后再推第二帧，验证 seq 去重。"""
    path = "/api/cam.mjpg?k=" + urllib.parse.quote(token, safe="")
    s = socket.create_connection(("127.0.0.1", HTTP_PORT), timeout=8)
    s.settimeout(8)
    try:
        s.sendall(("GET " + path + " HTTP/1.1\r\n"
                   "Host: 127.0.0.1:%d\r\n"
                   "Connection: close\r\n\r\n" % HTTP_PORT).encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        head, _, body = buf.partition(b"\r\n\r\n")
        sent_second = False
        deadline = time.time() + 8
        while time.time() < deadline:
            if jpeg1 in body and not sent_second:
                send_packet(cam_sock, jpeg2)
                sent_second = True
            if jpeg1 in body and jpeg2 in body:
                break
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            body += chunk
        return head.decode("utf-8", "replace"), body
    finally:
        s.close()


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.06 摄像头 MJPEG 流闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary()
        return
    chk("可执行文件存在", True)

    api_src = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    http_src = open(os.path.join(RUST, "src", "http.rs"), encoding="utf-8").read()
    cam_src = open(os.path.join(RUST, "src", "bridge_service.rs"), encoding="utf-8").read()
    chk("路由挂上 /api/cam.mjpg", '"/api/cam.mjpg"' in api_src)
    chk("响应头是 multipart/x-mixed-replace",
        "multipart/x-mixed-replace; boundary=frame" in http_src)
    stream_branch = ""
    if "let header = if let Some(kind) = resp.stream" in http_src:
        stream_branch = http_src.split("let header = if let Some(kind) = resp.stream", 1)[1] \
                                .split("} else {", 1)[0]
        stream_branch = "\n".join(
            line for line in stream_branch.splitlines()
            if not line.strip().startswith("//"))
    chk("长连接分支不写 Content-Length",
        "pub fn cam_mjpeg()" in http_src and "Content-Length" not in stream_branch)
    chk("用 seq 去重而不是重复最新帧", "latest_with_seq" in cam_src
        and "g.seq += 1" in cam_src)
    chk("20 秒无新帧断开让 OBS 重连", "Duration::from_secs(20)" in http_src)

    token_cfg = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8"))
    token = token_cfg.get("token", "")
    chk("读到本机 token（非空）", bool(token))
    rust_ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    chk("Rust 版本线独立 r0.xx", rust_ver.startswith("r0."), rust_ver)

    env = dict(os.environ)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env["AGENTDASH_RUST_PORT"] = str(HTTP_PORT)
    env["AGENTDASH_RUST_CAM_PORT"] = str(CAM_PORT)
    env["AGENTDASH_RUST_MIC_PORT"] = str(MIC_PORT)
    env["AGENTDASH_RUST_BRIDGE"] = "1"
    env["AGENTDASH_RUST_SINK"] = "off"
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cam_sock = None
    try:
        ready = wait_until(lambda: http("/api/ping")[0] == 200, 5)
        chk("Rust 服务 + 桥监听就绪", ready)
        if not ready:
            summary()
            return
        s, body = http("/api/ping")
        chk("/api/ping 版本与 rust/VERSION 一致",
            s == 200 and rust_ver in body, body[:120])

        # 先推第一帧，MJPEG 连接一打开就该拿到它
        jpeg1 = fake_jpeg(800, 240)
        jpeg2 = fake_jpeg(640, 360)
        cam_sock = socket.create_connection(("127.0.0.1", CAM_PORT), timeout=5)
        cam_sock.sendall(("AGENTAUTH " + token + "\n").encode("utf-8"))
        send_packet(cam_sock, jpeg1)
        chk("cam 推流后 status 点亮", wait_until(lambda:
            json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0) >= 1))

        head, stream_body = read_stream(token, jpeg1, jpeg2, cam_sock)
        chk("MJPEG 返回 200", head.startswith("HTTP/1.1 200"), head.splitlines()[0] if head else "")
        chk("Content-Type 对齐 OBS",
            "multipart/x-mixed-replace; boundary=frame" in head, head[:220])
        chk("长连接没有 Content-Length", "content-length:" not in head.lower(), head[:220])
        chk("body 是 multipart 分片", stream_body.count(b"--frame") >= 2
            and b"Content-Type: image/jpeg" in stream_body,
            "parts=%d bytes=%d" % (stream_body.count(b"--frame"), len(stream_body)))
        chk("两帧都真的送到 OBS 端", jpeg1 in stream_body and jpeg2 in stream_body,
            "first=%s second=%s" % (jpeg1 in stream_body, jpeg2 in stream_body))
        chk("同一帧不重复推（seq 去重）",
            stream_body.count(jpeg1) == 1 and stream_body.count(jpeg2) == 1,
            "c1=%d c2=%d" % (stream_body.count(jpeg1), stream_body.count(jpeg2)))

        # 错误 token 必须回 403，不能开流
        st, bad_body = http("/api/cam.mjpg", token="definitely_wrong",
                            query="k=definitely_wrong")
        chk("错误 token 拿不到流", st == 403 and "forbidden" in bad_body,
            "status=%s body=%s" % (st, bad_body[:80]))

        st, html = http("/cam.html")
        chk("/cam.html 仍可打开且指向 cam.mjpg",
            st == 200 and "cam.mjpg" in html, "status=%s" % st)

        # 并行隔离：Rust 闸门不能改变 Python 端口状态。
        # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
        # 也不允许 Rust 抢占/顶掉它。
        for port in (8865, 8868, 8869):
            now = py_port_open(port)
            chk("Python 版 %d 状态未被 Rust 改变" % port,
                now == PY_PORTS_BEFORE[port],
                "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))
    finally:
        try:
            if cam_sock:
                cam_sock.close()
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
