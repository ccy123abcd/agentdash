# -*- coding: utf-8 -*-
"""
ZoomCam —— 手机摄像头优先 / 笔记本摄像头兜底，喂给 OBS 虚拟摄像头。

作用：
  Zoom / 微信 / Teams 里把摄像头选成 "OBS Virtual Camera"，
  本进程会自动判断：
    - 手机在推流（/api/cam/status on:true 且 fps>0）→ 输出手机画面
    - 手机没推流 / 掉线                              → 自动切到笔记本 HD Webcam
    - 手机恢复                                       → 自动切回手机
  切换时保持虚拟摄像头不断流（用最后一帧顶住，避免黑屏）。

实现要点：
  · 手机源：轮询 /api/cam/frame.jpg + PIL 解码（无长连接，不怕首帧超时）
  · 笔记本源：ffmpeg dshow → rawvideo
  · 单实例：占用本地端口 38999 作为锁，第二个实例直接退出

依赖：pyvirtualcam, numpy, PIL, ffmpeg
运行：pythonw zoomcam.py（后台无窗口），日志写 zoomcam.log

r0.20 接通 Rust 版：新增两个可选环境变量，默认值与 Python 版完全一致——
  · AGENTDASH_BASE       AgentDash 服务地址，默认 http://127.0.0.1:8865（Python 服务端口）
                         Rust 版启动时设为 http://127.0.0.1:18865，让小工去 Rust 端拿手机帧。
  · AGENTDASH_APPS_JSON  token 来源 apps.json，默认 <项目>/dashboard/apps.json
                         Rust 版设为 Rust 安装目录的 dashboard/apps.json（token 不同）。
  不设这两个变量时行为一字不变，Python v1.67 产品版零影响。
"""
import os
import io
import sys
import json
import time
import queue
import socket
import threading
import subprocess
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(ROOT)
APPS = os.path.join(DASH, "dashboard", "apps.json")

W, H, FPS = 640, 360, 15
FRAME_BYTES = W * H * 3
FFMPEG = r"E:\Testsoftware\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe"


def find_ffmpeg():
    """按序找 ffmpeg，别写死本机路径 —— 换台电脑 / 打包后还要能用。

    1. 环境变量 AGENTDASH_FFMPEG
    2. 项目自带 bin\\ffmpeg.exe（打包时把 ffmpeg 放这儿最省事）
    3. 系统 PATH
    4. 开发机上的老路径（兜底，找不到就 None → 只跑手机源，不切笔记本）
    """
    cands = [os.environ.get("AGENTDASH_FFMPEG") or "",
             os.path.join(DASH, "bin", "ffmpeg.exe")]
    try:
        from shutil import which
        w = which("ffmpeg")
        if w:
            cands.append(w)
    except Exception:
        pass
    cands.append(FFMPEG)
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


FFMPEG = find_ffmpeg()
# r0.20：默认仍是 Python 的 8865；Rust 版拉起时通过环境变量指到 18865。
BASE = os.environ.get("AGENTDASH_BASE") or "http://127.0.0.1:8865"
LAPTOP_DEV = "HD Webcam"
LOG = os.path.join(ROOT, "zoomcam.log")
PIDFILE = os.path.join(ROOT, "zoomcam.pid")
# r0.22：闸门可在临时端口起隔离实例；默认仍是 38999，生产行为一字不变。
LOCK_PORT = int(os.environ.get("AGENTDASH_ZC_LOCK_PORT") or 38999)

STARTUP_GRACE = 6.0     # 新源初始化宽限期
DEAD_AFTER = 5.0        # 已出过帧的源，连续这么久没帧才判定死亡

# r0.20：token 来源可被环境变量覆盖（Rust 版用自己的 apps.json），默认与原来一致。
APPS = os.environ.get("AGENTDASH_APPS_JSON") or APPS
try:
    with open(APPS, "r", encoding="utf-8") as _f:
        TOKEN = json.load(_f).get("token", "")
except Exception:
    TOKEN = ""

STATUS_URL = "%s/api/cam/status?k=%s" % (BASE, TOKEN)
FRAME_URL = "%s/api/cam/frame.jpg?k=%s" % (BASE, TOKEN)


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def phone_ok():
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=2) as r:
            d = json.load(r)
        fps = float(d.get("fps", 0) or 0)
        # 帧率是硬证据：真有帧在来就算活着。
        # on 只作辅助判断（换链路时新旧连接并存，on 可能短暂抖动）
        return fps > 0.5 or (bool(d.get("on")) and fps > 0.0)
    except Exception:
        return False


class PhonePoller(object):
    """轮询 /api/cam/frame.jpg，PIL 解码成 numpy 帧。"""

    def __init__(self):
        import numpy as np
        from PIL import Image
        self._np = np
        self._Image = Image
        self.name = "phone"
        self.started = time.time()
        self.q = queue.Queue(maxsize=3)
        self.stop_evt = threading.Event()
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def _loop(self):
        interval = 1.0 / FPS
        while not self.stop_evt.is_set():
            t0 = time.time()
            try:
                with urllib.request.urlopen(FRAME_URL, timeout=2) as r:
                    data = r.read()
                if data:
                    im = self._Image.open(io.BytesIO(data)).convert("RGB")
                    if im.size != (W, H):
                        im = im.resize((W, H))
                    arr = self._np.asarray(im, dtype=self._np.uint8)
                    if self.q.full():
                        try:
                            self.q.get_nowait()
                        except queue.Empty:
                            pass
                    self.q.put(arr)
            except Exception:
                pass
            dt = time.time() - t0
            if dt < interval:
                time.sleep(interval - dt)

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        self.stop_evt.set()


class FfmpegSource(object):
    """ffmpeg 读 dshow 摄像头，rawvideo → numpy 帧。"""

    def __init__(self, name):
        import numpy as np
        self._np = np
        self.name = name
        self.started = time.time()
        self.q = queue.Queue(maxsize=3)
        self.stop_evt = threading.Event()
        cmd = [
            FFMPEG, "-hide_banner", "-loglevel", "error",
            "-f", "dshow", "-i", "video=%s" % LAPTOP_DEV,
            "-vf", "scale=%d:%d" % (W, H), "-r", str(FPS),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        # CREATE_NO_WINDOW：本脚本用 pythonw 跑，不带这个的话 ffmpeg 会闪黑窗口
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, bufsize=0,
                                     creationflags=0x08000000)
        self.th = threading.Thread(target=self._reader, daemon=True)
        self.th.start()

    def _reader(self):
        buf = bytearray(FRAME_BYTES)
        mv = memoryview(buf)
        while not self.stop_evt.is_set():
            got = 0
            while got < FRAME_BYTES:
                try:
                    n = self.proc.stdout.readinto(mv[got:])
                except Exception:
                    return
                if not n:
                    return
                got += n
            try:
                if self.q.full():
                    try:
                        self.q.get_nowait()
                    except queue.Empty:
                        pass
                self.q.put(self._np.frombuffer(bytes(buf), self._np.uint8).reshape(H, W, 3))
            except Exception:
                return

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        self.stop_evt.set()
        try:
            self.proc.terminate()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class NullSource(object):
    """没有 ffmpeg 时的兜底源：永远给不出帧。

    主循环会拿最后一帧顶住画面，同时继续找手机 —— 不会崩，也不会黑屏。
    """

    def __init__(self, name="laptop"):
        self.name = name
        self.started = time.time()

    def get(self, timeout=1.0):
        time.sleep(min(timeout, 0.2))
        return None

    def close(self):
        pass


def make_source(name):
    if name == "phone":
        return PhonePoller()
    if not FFMPEG:
        return NullSource("laptop")
    return FfmpegSource("laptop")


def main():
    import numpy as np
    import pyvirtualcam

    # 单实例锁：占住本地端口，第二个实例 bind 失败即退出
    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        guard.bind(("127.0.0.1", LOCK_PORT))
        guard.listen(1)
    except OSError:
        log("another ZoomCam instance already running (port %d busy), exit" % LOCK_PORT)
        return 0

    try:
        with open(PIDFILE, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass

    try:
        cam = pyvirtualcam.Camera(W, H, FPS, print_fps=False)
    except Exception as e:
        log("FATAL cannot open OBS Virtual Camera: %r" % (e,))
        return 1

    log("virtual cam ready: %s  %dx%d@%d" % (cam.device, W, H, FPS))

    src_name = "phone" if phone_ok() else "laptop"
    src = make_source(src_name)
    log("start source: %s" % src_name)

    last = np.zeros((H, W, 3), np.uint8)
    last_frame_at = 0.0
    next_check = time.time() + 2.0
    announced = False
    # 因为手机卡顿被强制切走后，先压住一段时间，避免 2 秒后又弹回手机来回抖
    hold_until = 0.0

    try:
        while True:
            if time.time() >= next_check:
                want = "phone" if (phone_ok() and time.time() >= hold_until) else "laptop"
                if want != src.name:
                    log("switch %s -> %s" % (src.name, want))
                    src.close()
                    src = make_source(want)
                    last_frame_at = 0.0
                    announced = False
                next_check = time.time() + 2.0

            frame = src.get(1.0)
            now = time.time()

            if frame is not None:
                last = frame
                last_frame_at = now
                if not announced:
                    log("source %s streaming" % src.name)
                    announced = True
            else:
                frame = last
                if last_frame_at == 0.0:
                    if now - src.started > STARTUP_GRACE:
                        log("%s gave no frame in %.0fs, switching" % (src.name, STARTUP_GRACE))
                        if src.name == "phone":
                            hold_until = now + 20.0
                        src.close()
                        src = make_source("laptop" if src.name == "phone" else "phone")
                        last_frame_at = 0.0
                        announced = False
                else:
                    if now - last_frame_at > DEAD_AFTER:
                        log("%s stalled %.0fs, switching" % (src.name, now - last_frame_at))
                        if src.name == "phone":
                            hold_until = now + 10.0
                            src.close()
                            src = make_source("laptop")
                        else:
                            src.close()
                            src = make_source("phone" if phone_ok() else "laptop")
                        last_frame_at = 0.0
                        announced = False

            try:
                cam.send(frame)
            except Exception as e:
                log("cam.send failed: %r, reopening virtual cam" % (e,))
                try:
                    cam.close()
                except Exception:
                    pass
                time.sleep(0.5)
                try:
                    cam = pyvirtualcam.Camera(W, H, FPS, print_fps=False)
                    log("virtual cam reopened")
                except Exception as e2:
                    log("reopen failed: %r" % (e2,))
                    time.sleep(2)
            cam.sleep_until_next_frame()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            src.close()
        except Exception:
            pass
        try:
            cam.close()
        except Exception:
            pass
        try:
            guard.close()
        except Exception:
            pass
        log("stopped")
    return 0


if __name__ == "__main__":
    # 外层看门狗：任何意外异常都不直接退出，重启主循环，避免“用一会儿就没了”
    _code = 0
    for _attempt in range(50):
        try:
            _code = main()
            break
        except KeyboardInterrupt:
            break
        except SystemExit:
            raise
        except Exception as _e:
            log("fatal: %r -- restart in 3s (attempt %d/50)" % (_e, _attempt + 1))
            time.sleep(3)
    sys.exit(_code)
