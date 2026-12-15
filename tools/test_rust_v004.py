# -*- coding: utf-8 -*-
"""Rust r0.04 闸门：配对窗口/确认/限速 + 配置写入 + 事件流 + 老 APK 窗口放行。

所有写入都指向 AGENTDASH_RUST_CONFIG_PATH / AGENTDASH_RUST_EVENTS_PATH 的临时副本，
绝不碰生产 apps.json / logs/events.jsonl；Python 8865/8868/8869 全程不动。
"""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
HTTP_PORT = 19973
CAM_PORT = 19974
MIC_PORT = 19975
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
tmpdir = None
cfg_path = None
events_path = None


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(path, token=None, query=None, body=None, method=None, base=BASE):
    url = base + path
    if query:
        url += "?" + query
    headers = {}
    data = None
    if token:
        headers["X-Token"] = token
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def http_peer(host, path, token=None, query=None):
    """从指定来源 IP 发 GET，用来验 /api/pair 的来源 IP 约束。"""
    url = path + ("?" + query if query else "")
    req = ("GET %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n%s\r\n\r\n"
           % (url, host, ("X-Token: %s\r\n" % token) if token else ""))
    sock = socket.create_connection((host, HTTP_PORT), timeout=5)
    sock.sendall(req.encode("utf-8"))
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            break
        rest += chunk
    sock.close()
    status = int(head.split(b" ")[1])
    return status, rest.decode("utf-8", "replace")


def wait_until(fn, seconds=3):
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
    global tmpdir, cfg_path, events_path
    print("=== Rust r0.04 配对/配置/事件闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary()
        return
    chk("可执行文件存在", True)

    src = {}
    for name in ("pair_auth.rs", "config_store.rs", "events.rs"):
        src[name] = open(os.path.join(RUST, "src", name), encoding="utf-8").read()
    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    chk("配对逻辑有窗口/确认/限速", all(x in src["pair_auth.rs"]
        for x in ("WINDOW_SECONDS", "take_approved", "FAIL_LIMIT", "lock_until")))
    chk("配置写入只改白名单且原子落盘",
        "fs::rename" in src["config_store.rs"] and "secret-abc" in src["config_store.rs"])
    chk("事件按 kind 出 speak_text", "speak_text" in src["events.rs"]
        and "need_input" in src["events.rs"])
    chk("?k= 仍优先于 X-Token", api.find('query_param("k")') < api.find('header("X-Token")'))

    tmpdir = tempfile.mkdtemp(prefix="agentdash-rust-v004-")
    origin = os.path.join(ROOT, "dashboard", "apps.json")
    cfg_path = os.path.join(tmpdir, "apps.json")
    events_path = os.path.join(tmpdir, "events.jsonl")
    shutil.copyfile(origin, cfg_path)
    token = json.load(open(origin, encoding="utf-8")).get("token", "")
    chk("测试配置副本含 token", bool(token))

    env = dict(os.environ)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env.update({
        "AGENTDASH_RUST_PORT": str(HTTP_PORT),
        "AGENTDASH_RUST_CAM_PORT": str(CAM_PORT),
        "AGENTDASH_RUST_MIC_PORT": str(MIC_PORT),
        "AGENTDASH_RUST_BRIDGE": "1",
        "AGENTDASH_RUST_SINK": "off",
        "AGENTDASH_RUST_CONFIG_PATH": cfg_path,
        "AGENTDASH_RUST_EVENTS_PATH": events_path,
    })
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        chk("服务就绪", wait_until(lambda: http("/api/ping")[0] == 200, 5))

        # ---- 配对窗口 ----
        s, body = http("/api/pair/status")
        d = json.loads(body)
        chk("默认配对窗口关闭", s == 200 and d.get("open") is False, body[:120])

        s, body = http_peer("127.0.0.2", "/api/pair")
        chk("窗口外新设备拿不到 token", s == 403 and "pair_locked" in body,
            "%s %s" % (s, body[:100]))

        s, body = http("/api/pair/open")
        chk("本机可开配对窗口", s == 200 and json.loads(body).get("ok") is True, body[:100])
        s, body = http_peer("127.0.0.2", "/api/pair")
        d = json.loads(body)
        nonce = d.get("poll", "")
        chk("窗口内生成待确认 nonce", s == 200 and d.get("pending") is True and bool(nonce),
            body[:140])

        s, body = http_peer("127.0.0.2", "/api/pair", query="poll=wrong_nonce")
        chk("错误 nonce 不发 token", s == 403 and "pair_pending" in body)

        s, body = http("/api/pair/confirm", body={"nonce": nonce, "allow": True})
        chk("本机确认同意", s == 200 and json.loads(body).get("ok") is True, body[:100])

        s, body = http_peer("127.0.0.2", "/api/pair", query="poll=" + nonce)
        got = json.loads(body).get("token", "")
        chk("轮询一次拿到 token", s == 200 and got == token)
        s, body = http_peer("127.0.0.2", "/api/pair", query="poll=" + nonce)
        chk("批准一次性消费", s == 403 and "pair_pending" in body)

        s, body = http("/api/pair/close")
        chk("本机可关窗口", s == 200 and json.loads(body).get("ok") is True)

        # ---- 配置写入（临时副本）----
        s, body = http("/api/config", token=token, body={
            "lang": "en", "theme": "light", "refresh_ms": 5000, "mic_auto": False})
        d = json.loads(body)
        chk("配置写入返回 200", s == 200 and d.get("ok") is True and d.get("lang") == "en",
            body[:140])
        saved = json.load(open(cfg_path, encoding="utf-8"))
        chk("token 未被配置写入改写", saved.get("token") == token)
        chk("配置值真的落盘", saved.get("theme") == "light"
            and saved.get("refresh_ms") == 5000 and saved.get("mic_auto") is False)
        chk("原始 apps.json 未被碰", json.load(open(origin, encoding="utf-8")).get("lang") != "en")
        s, body = http("/api/config", token=token)
        chk("GET /api/config 回读新值", s == 200 and json.loads(body).get("lang") == "en")

        # ---- 事件流（临时文件）----
        s, body = http("/api/events", token=token, body={
            "source": "HERMES", "kind": "approval", "text": "需要授权"})
        d = json.loads(body)
        ev = d.get("event", {})
        chk("事件写入带单调 id", s == 200 and ev.get("id", 0) > 0, body[:140])
        chk("按英文配置出 TTS 短句", ev.get("speak") is True
            and ev.get("speak_text") == "Needs your approval.", str(ev))
        s, body = http("/api/events", token=token, query="recent=5")
        chk("事件可回读", s == 200 and "需要授权" in body, body[:140])
        chk("事件只写临时路径", os.path.isfile(events_path))

        # ---- 老 APK 首帧：窗口内放行，窗口外拒绝 ----
        def send_legacy_frame():
            c = socket.create_connection(("127.0.0.1", CAM_PORT), timeout=5)
            c.sendall(struct.pack(">I", 3) + b"OLD")
            c.close()

        before = json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0)
        http("/api/pair/open")
        send_legacy_frame()
        chk("窗口内老 APK 首帧被收下", wait_until(lambda:
            json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0) > before))
        after = json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0)
        http("/api/pair/close")
        send_legacy_frame()
        time.sleep(0.4)
        again = json.loads(http("/api/cam/status", token=token)[1]).get("frames", 0)
        chk("窗口外老 APK 被拒绝", again == after, "after=%s again=%s" % (after, again))

        # ---- 并行隔离 ----
        # 并行隔离：Rust 闸门不能改变 Python 端口状态。
        # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
        # 也不允许 Rust 抢占/顶掉它。
        for port in (8865, 8868, 8869):
            now = py_port_open(port)
            chk("Python 版 %d 状态未被 Rust 改变" % port,
                now == PY_PORTS_BEFORE[port],
                "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)

    summary()


if __name__ == "__main__":
    main()
