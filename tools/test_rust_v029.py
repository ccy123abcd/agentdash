#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.29 闸门：电脑端浏览器直接打开 http://127.0.0.1:<端口>/ 页面空白修复。

验证：
  1) api.rs 有 host_is_loopback 且只认 127.0.0.1 / localhost / [::1] / ::1；
     注入条件同时要求 is_local(peer) 与 host_is_loopback(Host)（防 DNS rebinding）；
  2) 隔离实例：Host: 127.0.0.1 / localhost 的 GET / 在 </head> 前注入
     localStorage.setItem('agent_dash_token', "<token>")；Host: evil.example 不注入；
  3) ?k=<token> 旧路径仍然 200；/api/config 带 X-Token 正常返回 blocks 非空配置。
"""
import json
import os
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
API = os.path.join(RUST, "src", "api.rs")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def free_tcp():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def fetch(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main():
    print("== r0.29 PC page loopback token injection gate ==")
    src = open(API, encoding="utf-8").read()
    check("api.rs 有 host_is_loopback 并覆盖 4 个本机名",
          "fn host_is_loopback(req: &Request) -> bool" in src
          and 'name == "127.0.0.1" || name == "localhost" || name == "[::1]" || name == "::1"' in src)
    check("注入条件 = 回环 peer 且 Host 为本机名（防 DNS rebinding）",
          "if is_local(&req.peer) && host_is_loopback(req)" in src)
    check("注入 agent_dash_token 到 localStorage 且在 </head> 前",
          "localStorage.setItem('agent_dash_token',{})" in src
          and 'html.find("</head>")' in src)

    td = tempfile.mkdtemp(prefix="agentdash-v029-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    token = "k" * 32
    open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
        "<html><head><title>t</title></head><body>ok</body></html>")
    apps = os.path.join(dash, "apps.json")
    open(apps, "w", encoding="utf-8").write(json.dumps({"token": token, "lang": "zh"}))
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
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT"):
        env.pop(k, None)
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port
    try:
        up = False
        for _ in range(100):
            try:
                if fetch(base + "/api/ping")[0] == 200:
                    up = True; break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离实例已启动", up)
        if up:
            inject = "localStorage.setItem('agent_dash_token',\"%s\")" % token
            s1, b1 = fetch(base + "/", {"Host": "127.0.0.1:%d" % port})
            check("Host 127.0.0.1 注入 token 且在 </head> 前",
                  s1 == 200 and inject in b1 and b1.find(inject) < b1.find("</head>"), b1[:300])
            s2, b2 = fetch(base + "/", {"Host": "localhost:%d" % port})
            check("Host localhost 同样注入", s2 == 200 and inject in b2, b2[:300])
            s3, b3 = fetch(base + "/", {"Host": "evil.example"})
            check("Host evil.example 不注入（防 DNS rebinding）",
                  s3 == 200 and "agent_dash_token" not in b3, b3[:300])
            s4, b4 = fetch(base + "/?k=" + token, {"Host": "127.0.0.1:%d" % port})
            check("?k= 旧路径仍 200 且页面完整", s4 == 200 and "</html>" in b4)
            s5, b5 = fetch(base + "/api/config", {"X-Token": token})
            ok5 = False
            try:
                j = json.loads(b5)
                ok5 = s5 == 200 and isinstance(j.get("blocks"), list) and len(j.get("blocks")) > 0
            except Exception:
                pass
            check("带 X-Token 的 /api/config 返回非空 blocks", ok5, b5[:200])
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close(); errf.close()

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
