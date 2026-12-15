# -*- coding: utf-8 -*-
"""Rust 版 r0.01 闸门：验证独立端口、鉴权顺序、占位符注入、页面渲染。

不依赖 cargo/pip 额外库，只用标准库 + 本机 curl（或 urllib）。
测试会临时启动 Rust 服务在独立端口，结束即关闭，不碰 Python 版 8865。
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PORT = 19965  # 测试专用端口，和 18865/8865 都错开
BASE = "http://127.0.0.1:%d" % PORT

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
    tag = "OK  " if ok else "FAIL"
    print("  %s %s%s" % (tag, name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(path, token=None, query=None):
    url = BASE + path
    if query:
        url += "?" + query
    headers = {}
    if token:
        headers["X-Token"] = token
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main():
    print("=== Rust r0.01 闸门 ===\n")

    # 静态检查
    chk("Rust 可执行文件存在", os.path.isfile(EXE),
        "先 cargo build --release" if not os.path.isfile(EXE) else "")
    if not os.path.isfile(EXE):
        summary()
        return

    spec = open(os.path.join(RUST, "SPEC.md"), encoding="utf-8").read()
    chk("版本线独立 r0.01", "r0.01" in spec and "rv0.01" in spec)
    chk("独立端口约定 18865", "18865" in spec)
    chk("不做托盘/麦克风/看门狗边界明确",
        all(x in spec for x in ("托盘", "麦克风", "看门狗")))

    api_src = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    # v1.67 教训：?k= 必须先命中直接放行，不能先记 fail。
    # r0.04 起 authed() 有 pair_auth::fail，但必须在两种凭证都没命中之后。
    start = api_src.find("fn authed")
    end = api_src.find("\n}\n", start)
    body = api_src[start:end] if start >= 0 and end > start else ""
    kpos = body.find('query_param("k")')
    hpos = body.find('header("X-Token")')
    fpos = body.find("::fail(")
    chk("?k= 检查在 X-Token 之前", 0 <= kpos < hpos, "k@%d h@%d" % (kpos, hpos))
    chk("?k= 命中直接 return true", "return true;" in body[kpos:hpos] if kpos >= 0 else False)
    chk("fail 只在两种凭证都未命中之后（不踩 v1.67 坑）", fpos > hpos >= 0,
        "k@%d h@%d fail@%d" % (kpos, hpos, fpos))

    cfg = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8"))
    token = cfg.get("token", "")

    env = dict(os.environ)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env["AGENTDASH_RUST_PORT"] = str(PORT)
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # 等就绪
        ready = False
        for _ in range(30):
            try:
                s, _ = http("/api/ping")
                if s == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        chk("服务启动并就绪", ready)

        s, body = http("/api/ping")
        d = json.loads(body) if s == 200 else {}
        expect_ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
        chk("/api/ping 版本与 rust/VERSION 一致", s == 200 and d.get("engine") == "rust"
            and d.get("version") == expect_ver,
            "status=%s version=%s expect=%s" % (s, d.get("version"), expect_ver))

        s, body = http("/api/stats", token=token)
        chk("/api/stats X-Token 放行", s == 200)
        chk("/api/stats 结构含 stats 字段", s == 200 and '"mem"' in body and '"cpu"' in body)

        s, body = http("/api/stats", query="k=" + token)
        chk("/api/stats ?k= 放行（图标场景）", s == 200)

        s, _ = http("/api/stats", token="definitely_wrong")
        chk("/api/stats 错误 token 拒绝", s == 403)

        s, body = http("/")
        chk("首页返回 HTML", s == 200 and "<!DOCTYPE html>" in body)

        s, body = http("/api/i18n")
        chk("/api/i18n 免鉴权可用", s == 200)

        s, body = http("/")
        leftovers = [p for p in ("__AGENT_THEME__", "__AGENT_HOSTS__",
                                 "__AGENT_DESKTOP__", "__AGENT_PLAY__", "__I18N__")
                     if p in body]
        chk("首页占位符全部注入", not leftovers, "残留=%s" % leftovers)

        s, body = http("/api/mic/status", token=token)
        d = json.loads(body)
        chk("未开桥时 mic/status 明确离线", s == 200 and d.get("on") is False
            and "sink_ok" in d, "body=%s" % body[:120])

        # 并行隔离：Python 版 8865 必须还在
        # 并行隔离：Rust 闸门不能改变 Python 8865 的状态。
        # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
        # 也不允许 Rust 抢占/顶掉它。
        now = py_port_open(8865)
        chk("Python 版 8865 状态未被 Rust 改变", now == PY_PORTS_BEFORE[8865],
            "before=%s after=%s" % (PY_PORTS_BEFORE[8865], now))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    summary()


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


if __name__ == "__main__":
    main()
