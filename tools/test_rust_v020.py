#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.20 闸门：虚拟摄像头复用 Python zoomcam + 启动清理 + 默认前置。

覆盖三件事：
  1) 静态接线：Rust 启动时拉 zoomcam.py、Python 侧两个环境变量有默认值、启动清理脚本顺序正确、
     前端「从关到开」会回正前置；中英 parity 四项空。
  2) 运行时（隔离）：复制 zoomcam.py 到临时目录 + stub pyvirtualcam + 假 HTTP 服务，
     证明 AGENTDASH_BASE / AGENTDASH_APPS_JSON 真的被用上，且虚拟摄像头能收到帧。
  3) 历史口径：不碰生产 38999 / 18865 / 8868 / 8869，不写生产 token / 日志 / pid。

本闸门不硬编码任何开发机路径，也不含真实 token。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
PY = os.path.join(ROOT, "runtime", "python", "python.exe")
ZOOMCAM = os.path.join(ROOT, "zoomcam", "zoomcam.py")
TOKEN = "gate-token-not-real"
OK = FAIL = SKIP = 0
SEEN_TOKENS = []
JPEG = b""


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def skip(name, why):
    global SKIP
    SKIP += 1
    print("SKIP", name, why)


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def port_busy(port):
    s = socket.socket()
    s.settimeout(0.2)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


STUB = """\
import os
import time

MARK = os.environ["AGENTDASH_ZC_MARK"]

class Camera:
    device = "stub virtual camera"

    def __init__(self, w, h, fps, print_fps=False):
        self.n = 0
        self._line("OPEN %dx%d@%d" % (w, h, fps))

    def _line(self, text):
        with open(MARK, "a", encoding="utf-8") as f:
            f.write(text + "\\n")

    def send(self, frame):
        self.n += 1
        if self.n == 1 or self.n % 10 == 0:
            self._line("FRAME %d" % self.n)

    def sleep_until_next_frame(self):
        time.sleep(0.02)

    def close(self):
        self._line("CLOSE")
"""


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def handle_error(self, request, client_address):
        # 子进程被 terminate 时连接会断，这是闸门收尾噪声，不是失败。
        pass

    def _token(self):
        if "k=" not in self.path:
            return ""
        return self.path.split("k=", 1)[1].split("&", 1)[0]

    def do_GET(self):
        SEEN_TOKENS.append(self._token())
        if self.path.startswith("/api/cam/status"):
            body = b'{"on":true,"fps":10,"link":"usb"}'
            ctype = "application/json"
        elif self.path.startswith("/api/cam/frame.jpg"):
            body = JPEG
            ctype = "image/jpeg"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def wait_text(path, needle, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            txt = read(path)
            if needle in txt:
                return txt
        except Exception:
            pass
        time.sleep(0.1)
    return ""


def static_checks():
    main = read(os.path.join(RUST, "src", "main.rs"))
    zc_rs = read(os.path.join(RUST, "src", "zoomcam.rs"))
    zc_py = read(ZOOMCAM)
    html = read(os.path.join(ROOT, "dashboard", "index.html"))
    pkg = read(os.path.join(RUST, "tools", "package_rust.py"))
    cleanup = read(os.path.join(RUST, "tools", "cleanup_old.bat"))

    check("main.rs 已接线 zoomcam::ensure_zoomcam", "zoomcam::ensure_zoomcam()" in main)
    check("Rust 传 AGENTDASH_BASE/APPS_JSON", "AGENTDASH_BASE" in zc_rs
          and "AGENTDASH_APPS_JSON" in zc_rs)
    check("Rust 用 38999 单实例锁兜底", "38999" in zc_rs)
    check("Python 侧 BASE 默认仍是 8865",
          'os.environ.get("AGENTDASH_BASE") or "http://127.0.0.1:8865"' in zc_py)
    check("Python 侧 APPS_JSON 可覆盖",
          'os.environ.get("AGENTDASH_APPS_JSON") or APPS' in zc_py)

    idx_watchdog = cleanup.find("--watchdog-loop")
    idx_taskkill = cleanup.find("taskkill /IM agentdash-rust.exe")
    check("清理顺序：先 watchdog 后 server",
          0 <= idx_watchdog < idx_taskkill, (idx_watchdog, idx_taskkill))
    check("清理脚本用延迟展开确认端口", "!FREE!" in cleanup and ":8866 " in cleanup)
    check("打包白名单带 cleanup_old.bat", "cleanup_old.bat" in pkg)

    check("前端开摄像头会读 camState().cam",
          "JSON.parse(api.camState()).cam === 0" in html)
    check("前端必要时翻回前置", "camFrontTimer" in html and "api.camFlip()" in html)

    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    check("中英 parity 四项空", all(not v for v in parity.values()), parity)


def runtime_checks():
    if not os.path.isfile(PY) or not os.path.isfile(ZOOMCAM):
        skip("zoomcam 环境变量运行时验证", "缺 runtime/python 或 zoomcam.py")
        return
    if port_busy(38999):
        skip("zoomcam 环境变量运行时验证", "38999 已被占用，避免碰生产实例")
        return

    td = tempfile.mkdtemp(prefix="v020-")
    stubdir = os.path.join(td, "stub")
    os.makedirs(stubdir, exist_ok=True)
    with open(os.path.join(stubdir, "pyvirtualcam.py"), "w", encoding="utf-8") as f:
        f.write(STUB)
    shutil.copy2(ZOOMCAM, os.path.join(td, "zoomcam.py"))

    jpeg_path = os.path.join(td, "frame.jpg")
    code = ("import sys\nfrom PIL import Image\n"
            "Image.new('RGB', (32, 18), (12, 34, 56)).save(sys.argv[1])\n")
    r = subprocess.run([PY, "-c", code, jpeg_path], capture_output=True, text=True)
    global JPEG
    if r.returncode != 0 or not os.path.isfile(jpeg_path):
        skip("zoomcam 环境变量运行时验证", "runtime python 无法生成测试帧")
        shutil.rmtree(td, ignore_errors=True)
        return
    with open(jpeg_path, "rb") as f:
        JPEG = f.read()

    apps = os.path.join(td, "apps.json")
    with open(apps, "w", encoding="utf-8") as f:
        json.dump({"token": TOKEN}, f)
    mark = os.path.join(td, "cam.mark")
    port = free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), FakeHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    # r0.22：生产 ZoomCam 可能正占着 38999，闸门用独立锁端口起隔离实例。
    lock_port = free_port()
    if lock_port == port:
        lock_port += 1
    env = os.environ.copy()
    env.update({
        "AGENTDASH_BASE": "http://127.0.0.1:%d" % port,
        "AGENTDASH_APPS_JSON": apps,
        "AGENTDASH_ZC_LOCK_PORT": str(lock_port),
        "AGENTDASH_ZC_MARK": mark,
        "PYTHONPATH": stubdir + os.pathsep + env.get("PYTHONPATH", ""),
    })
    proc = subprocess.Popen([PY, os.path.join(td, "zoomcam.py")], cwd=td, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        opened = wait_text(mark, "OPEN", timeout=8.0)
        check("stub 虚拟摄像头被打开", "OPEN 640x360@15" in opened, opened[-160:])
        framed = wait_text(mark, "FRAME", timeout=8.0)
        check("虚拟摄像头收到手机源帧", "FRAME" in framed, framed[-160:])
        check("AGENTDASH_BASE 生效（假服务收到请求）", len(SEEN_TOKENS) > 0, SEEN_TOKENS[:3])
        check("AGENTDASH_APPS_JSON 生效（token 来自临时配置）",
              bool(SEEN_TOKENS) and all(t == TOKEN for t in SEEN_TOKENS), SEEN_TOKENS[:3])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)
        shutil.rmtree(td, ignore_errors=True)


def main():
    print("== r0.20 virtual-cam / cleanup / front-cam gate ==")
    static_checks()
    runtime_checks()
    print("RESULT pass=%d fail=%d skip=%d" % (OK, FAIL, SKIP))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
