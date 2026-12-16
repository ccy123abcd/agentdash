#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.18 闸门：把 Rust 设置页上所有「点了没反应」的接口逐项打一遍。

隔离：临时 apps.json / events / logs / license / update state，绝不碰生产配置；
假 Worker 同时模拟审批、兑换码同步、更新清单，全程只监听 127.0.0.1。
"""
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
TOKEN = "gate-token-not-real"

def next_rust_version():
    """假更新清单必须永远比当前 rust/VERSION 高一位，闸门才不会随发版失效。"""
    with open(os.path.join(RUST, "VERSION"), encoding="utf-8") as f:
        m = re.match(r"r(\d+)\.(\d+)", f.read().strip())
    if not m:
        raise SystemExit("bad rust/VERSION")
    return "r%s.%02d" % (m.group(1), int(m.group(2)) + 1)

FAKE_VERSION = next_rust_version()
OK = 0
FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def make_update_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("VERSION", "r0.19\n")
        z.writestr("agentdash-rust.exe", b"fake exe bytes for gate\n")
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest()


class FakeWorker(BaseHTTPRequestHandler):
    approvals = [{
        "id": "wb-test-100-abc", "status": "pending", "agent": "openclaw",
        "title": "闸门测试", "description": "审批代理自检",
        "created_at": int(time.time()), "expires_at": int(time.time()) + 120,
    }]

    def log_message(self, *_):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/agentdash/approvals":
            return self._json(200, {"ok": True, "approvals": self.approvals})
        if path == "/api/agentdash/revoked":
            return self._json(200, {"updated_at": int(time.time()), "revoked": []})
        if path == "/latest.json":
            manifest = {
                "version": FAKE_VERSION, "download_url": self.server.claim_url + "/pkg.zip",
                "sha256": self.server.sha, "size": self.server.zip_size,
                "filename": "AgentDash-Rust-%s.zip" % FAKE_VERSION, "note": "闸门假清单",
            }
            return self._json(200, manifest)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._read()
        if path == "/api/agentdash/approvals":
            item = dict(self.approvals[0])
            item["id"] = "wb-test-created"
            item["title"] = body.get("title", "")
            return self._json(201, {"ok": True, "approval": item})
        if path.endswith("/decision"):
            return self._json(200, {"ok": True,
                                    "approval": {"id": path.split("/")[-2], "status": "decided"}})
        if path == "/api/agentdash/redeemed":
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "not found"})


def serve_file(server, data, ctype):
    server.send_response(200)
    server.send_header("Content-Type", ctype)
    server.send_header("Content-Length", str(len(data)))
    server.end_headers()
    server.wfile.write(data)


class UpdateHandler(FakeWorker):
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/pkg.zip":
            return serve_file(self, self.server.zip_data,
                              "application/zip")
        return super().do_GET()


def http(url, method="GET", body=None, token=True, timeout=8):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Token"] = TOKEN
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def get_json(base, path, **kw):
    code, raw, _ = http(base + path, **kw)
    try:
        return code, json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        return code, {}


def main():
    global OK, FAIL
    if not os.path.isfile(EXE):
        print("FAIL exe missing:", EXE)
        return 2
    zip_data, sha = make_update_zip()
    worker_port = free_port()
    worker = ThreadingHTTPServer(("127.0.0.1", worker_port), UpdateHandler)
    worker.claim_url = "http://127.0.0.1:%d" % worker_port
    worker.sha = sha
    worker.zip_size = len(zip_data)
    worker.zip_data = zip_data
    threading.Thread(target=worker.serve_forever, daemon=True).start()
    base_worker = worker.claim_url

    port = free_port()
    base = "http://127.0.0.1:%d" % port
    with tempfile.TemporaryDirectory(prefix="agentdash-rust-v018-") as td:
        apps = os.path.join(td, "apps.json")
        scan = os.path.join(td, "scan")
        os.makedirs(scan, exist_ok=True)
        with open(os.path.join(scan, "sample.lnk"), "w", encoding="utf-8") as f:
            f.write("fake shortcut for folder listing")
        system_root = os.environ.get("SystemRoot", "C:/Windows")
        explorer = os.path.join(system_root, "explorer.exe").replace("/", "\\")
        cfg = {
            "token": TOKEN, "lang": "zh", "theme": "dark", "refresh_ms": 3000,
            "folder": scan, "blocks": ["mem", "top"], "usb_tether": "auto",
            "apps": [
                {"id": "explorer", "name": "Explorer", "type": "exe",
                 "target": explorer, "proc": "explorer.exe"},
                {"id": "youtube", "name": "YouTube", "type": "url",
                 "target": "https://www.youtube.com/"},
            ],
        }
        with open(apps, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        claude = os.path.join(td, "claude", "gateproj")
        os.makedirs(claude, exist_ok=True)
        ev = {"type": "assistant", "message": {"stop_reason": "end_turn"},
              "cwd": os.path.join(td, "gateproj")}
        with open(os.path.join(claude, "session.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

        env = os.environ.copy()
        env.update({
            "AGENTDASH_DASHBOARD_DIR": os.path.join(ROOT, "dashboard"),
            "AGENTDASH_RUST_CONFIG_PATH": apps,
            "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "events.jsonl"),
            "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
            "AGENTDASH_RUST_LICENSE_STATE": os.path.join(td, "license_state.json"),
            "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "update-state.json"),
            "AGENTDASH_RUST_PORT": str(port),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_APPROVAL_BASE": base_worker + "/api/agentdash/approvals",
            "AGENTDASH_VOUCHER_API": base_worker + "/api/agentdash",
            "AGENTDASH_RUST_UPDATE_TEST": "1",
            "AGENTDASH_RUST_UPDATE_MANIFEST": base_worker + "/latest.json",
            "AGENTDASH_CLAUDE_DIR": os.path.join(td, "claude"),
        })
        proc = subprocess.Popen([EXE, "--server"], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ready = False
            for _ in range(120):
                try:
                    code, raw, _ = http(base + "/api/ping", token=False, timeout=0.4)
                    if code == 200 and b'"engine":"rust"' in raw:
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            check("服务启动并回 /api/ping", ready)

            code, j = get_json(base, "/api/ping", token=False)
            check("引擎标识是 rust", j.get("engine") == "rust", j)

            fields = ["folder", "blocks", "all_blocks", "block_sizes", "default_folder", "apps",
                      "haptic", "mic_auto", "keep_screen", "auto_update", "diag_enabled",
                      "usb_tether", "font_scale", "api_keys_configured", "diag_endpoint",
                      "lang", "theme", "refresh_ms"]
            code, j = get_json(base, "/api/config")
            check("GET /api/config 全字段", code == 200 and all(k in j for k in fields),
                  [k for k in fields if k not in j])
            check("GET /api/config 不回传 token", "token" not in j)

            code, _ = get_json(base, "/api/config", method="POST", body={"blocks": []})
            check("空模块列表被拒", code == 400, code)

            code, j = get_json(base, "/api/config", method="POST", body={
                "blocks": ["mem", "quota"], "lang": "en", "theme": "light",
                "refresh_ms": 9999, "block_sizes": {"log": [6, 2], "cpu": [6, 2]},
            })
            check("POST /api/config 规范化写盘", code == 200 and j.get("lang") == "en"
                  and j.get("theme") == "light" and j.get("refresh_ms") == 3000, j)
            check("block_sizes 只收合法形态", all(
                k in (j.get("block_sizes") or {}) for k in ["mem", "net", "cpu", "gpu", "log", "quota"]), j.get("block_sizes"))
            with open(apps, encoding="utf-8") as f:
                saved = json.load(f)
            check("配置写盘保留 token", saved.get("token") == TOKEN)

            code, j = get_json(base, "/api/folder")
            entries = j.get("entries") or []
            check("GET /api/folder 列出口令图标 URL", code == 200 and len(entries) == 1
                  and "k=" + TOKEN in entries[0].get("icon", ""), j)
            code, j = get_json(base, "/api/folder?path=" + urllib.parse.quote(
                os.path.join(td, "other"), safe=""))
            check("/api/folder 越界拒绝", code in (403, 404), code)

            code, raw, hdr = http(base + "/api/icon?p=" + urllib.parse.quote(explorer))
            check("GET /api/icon 回 PNG", code in (200, 404) and (code == 404 or raw[:8] == b"\x89PNG\r\n\x1a\n"), code)

            code, j = get_json(base, "/api/launch", method="POST", body={"id": "missing"})
            check("未知 app 启动被拒", code == 404, code)
            code, j = get_json(base, "/api/launch", method="POST", body={"id": "explorer"})
            check("白名单 exe 启动/切换", code == 200 and j.get("ok") is True, j)

            code, j = get_json(base, "/api/approval/poll?since=0")
            check("审批代理 poll", code == 200 and j.get("ok") is True and len(j.get("approvals") or []) >= 1, j)
            code, j = get_json(base, "/api/approval/test", method="POST",
                               body={"title": "闸门测试"})
            check("审批代理 test", code in (200, 201) and j.get("ok") is True, j)
            code, j = get_json(base, "/api/approval/decide", method="POST",
                               body={"id": "wb-test-100-abc", "decision": "bad"})
            check("非法审批决定被拒", code == 400 and "invalid_decision" in str(j), j)
            code, j = get_json(base, "/api/approval/decide", method="POST",
                               body={"id": "wb-test-100-abc", "decision": "allow-once"})
            check("审批决定 allow-once", code == 200 and j.get("ok") is True, j)
            code, j = get_json(base, "/api/approval/wb-test-100-abc/decision", method="POST",
                               body={"decision": "deny"})
            check("动态审批决定路由", code == 200 and j.get("ok") is True, j)

            code, j = get_json(base, "/api/diag/preview")
            check("诊断预览字段", code == 200 and "excluded" in j and "token" in j.get("excluded", []), j)
            code, j = get_json(base, "/api/diag/send", method="POST", body={"reason": "manual"})
            check("诊断默认不外发", code == 200 and j.get("sent") is False and j.get("reason") == "disabled", j)

            code, j = get_json(base, "/api/voucher/status")
            check("兑换码状态不回明文", code == 200 and isinstance(j.get("valid_codes"), int)
                  and "code" not in j, j)
            code, j = get_json(base, "/api/voucher/sync", method="POST", body={})
            check("兑换码后台同步", code == 200 and j.get("ok") is True, j)

            code, j = get_json(base, "/api/mic/sample.wav")
            check("无录音时 sample.wav 明确 404", code == 404, code)

            code, raw, hdr = http(base + "/api/apk/latest")
            apk_file = os.path.join(ROOT, "apk", "dist", "agent-dash.apk")
            if os.path.isfile(apk_file):
                j = json.loads(raw.decode("utf-8", "ignore"))
                check("APK 元数据含 sha256/size", code == 200 and len(j.get("sha256", "")) == 64
                      and j.get("size", 0) > 0, j)
            else:
                check("无 APK 时明确 404", code == 404, code)

            code, j = get_json(base, "/api/hermes/selftest", method="POST", body={})
            check("HERMES 自检不崩服务", code in (200, 404, 500), code)
            code, j = get_json(base, "/api/claude/selftest", method="POST", body={})
            check("Claude 自检产事件", code == 200 and j.get("ok") is True
                  and j.get("source") == "CLAUDE", j)
            code, j = get_json(base, "/api/events?after=0")
            check("自检事件进统一事件流", any(e.get("source") == "CLAUDE"
                                      for e in (j.get("events") or [])), j)

            code, j = get_json(base, "/api/update/check", token=False)
            check("更新检查识别 Rust 版本线", code == 200 and j.get("has_update") is True
                  and j.get("latest") == FAKE_VERSION, j)
            code, j = get_json(base, "/api/update/status")
            check("更新状态初始 available", j.get("status") == "available", j)
            code, j = get_json(base, "/api/update/install", method="POST", body={})
            check("未下载前安装被拒", code == 400 and j.get("error") == "no_staged_package", j)
            code, j = get_json(base, "/api/update/download", method="POST", body={})
            check("用户确认后开始下载", code == 200 and j.get("ok") is True, j)
            done = False
            for _ in range(100):
                _, st = get_json(base, "/api/update/status")
                if st.get("status") == "downloaded":
                    done = True
                    break
                if st.get("status") == "error":
                    break
                time.sleep(0.1)
            check("下载包经 sha256/size 校验", done, st)
            code, raw, _ = http(base + "/", token=False)
            check("前端页面仍可加载", code == 200 and b"<html" in raw.lower(), code)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            worker.shutdown()

    html = open(os.path.join(ROOT, "dashboard", "index.html"), encoding="utf-8").read()
    check("播放键不再切暂停假状态", "let isPlaying" not in html
          and " $('playIco').innerHTML = '<path d=\"M8 5v14l11-7z\"/>'" in html)
    check("播放键文案仍走 i18n", "media_play" in html)

    print("RESULT %d PASS / %d FAIL" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
