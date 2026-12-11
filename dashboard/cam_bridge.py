# -*- coding: utf-8 -*-
"""手机摄像头 → 电脑

手机端（APK 里的 CamService）把摄像头画面压成 JPEG，用一条 TCP 连接
一直往电脑 8868 端口推。这里收下来只保留"最新一帧"，然后：

  · /api/cam/frame.jpg   给网页预览用（拉一张图）
  · /api/cam.mjpg        MJPEG 流，OBS 的「媒体源」填这个地址就能当摄像头
  · /api/cam/status      帧率 / 码率 / 分辨率

协议：4 字节大端长度 + JPEG 数据，循环。故意做得极简——手机端不用管
重连、分片，断了就重新连，电脑这边只认最新帧。
"""
import socket
import struct
import threading
import time


def _lic_ok(kind="camera"):
    """v0.28：Pro 门控。授权模块缺失 / 未激活且试用过期一律不放行（fail-closed）。

    allowed() 自带 10 秒缓存，视频每帧调一次也只是字典查表，不会每帧验签。
    """
    try:
        import license_core
        return license_core.allowed(kind)
    except Exception:
        return False


PORT = 8868
MAX_FRAME = 4 * 1024 * 1024      # 单帧上限 4MB，超过就当协议错乱

_LOCK = threading.Lock()
_LATEST = None                   # 最新一帧 JPEG
_SEQ = 0                         # 帧序号，MJPEG 靠它判断有没有新帧
_RECENT = []                     # 最近 3 秒的 (时间, 字节数)，算帧率和码率
_CONN_SEQ = 0                    # 连接编号，用来分辨"这条连接还是不是当前那条"
_CUR_CONN = 0                    # 当前有效连接的编号
_STATE = {
    "on": False, "client": "", "frames": 0, "since": 0.0,
    "w": 0, "h": 0, "fps": 0.0, "kbps": 0.0, "error": "",
}


def _jpeg_size(jpeg):
    """从 JPEG 的 SOF 段读宽高，读不到就返回 0,0（不引第三方库）"""
    try:
        i, n = 2, len(jpeg)
        while i < n - 9:
            if jpeg[i] != 0xFF:
                i += 1
                continue
            m = jpeg[i + 1]
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                     0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h = (jpeg[i + 5] << 8) | jpeg[i + 6]
                w = (jpeg[i + 7] << 8) | jpeg[i + 8]
                return w, h
            if m == 0xD8 or m == 0xD9 or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            seg = (jpeg[i + 2] << 8) | jpeg[i + 3]
            i += 2 + seg
    except Exception:
        pass
    return 0, 0


def _push(jpeg):
    global _LATEST, _SEQ
    now = time.time()
    w, h = _jpeg_size(jpeg)
    with _LOCK:
        _LATEST = jpeg
        _SEQ += 1
        # 有帧进来就一定是"在推"，别让上一条连接的收尾把它置成 False
        _STATE["on"] = True
        _STATE["frames"] += 1
        if w and h:
            _STATE["w"], _STATE["h"] = w, h
        _RECENT.append((now, len(jpeg)))
        cut = now - 3.0
        while _RECENT and _RECENT[0][0] < cut:
            _RECENT.pop(0)
        if len(_RECENT) >= 2:
            span = max(0.2, _RECENT[-1][0] - _RECENT[0][0])
            _STATE["fps"] = round((len(_RECENT) - 1) / span, 1)
            _STATE["kbps"] = round(sum(b for _, b in _RECENT) / span / 1024.0, 0)


def _serve_conn(conn, addr):
    global _CONN_SEQ, _CUR_CONN
    ip = addr[0]
    # v1.61 安全修复：先验 token 握手，验不过立即断开（fail-closed）。
    # 老 APK 无握手 → 只有配对窗口开着时放行一次并提示升级。
    try:
        import bridge_auth
        ok, legacy = bridge_auth.read_handshake(conn, allow_legacy=True)
    except Exception:
        ok, legacy = False, False       # 鉴权模块缺失 = 一律拒绝
    if not ok:
        try:
            conn.close()
        except Exception:
            pass
        return
    if legacy:
        print("[cam_bridge] 老版 APK 在配对窗口内放行一次，请升级到 v1.61")
    conn.settimeout(15)
    with _LOCK:
        _CONN_SEQ += 1
        my_id = _CONN_SEQ
        _CUR_CONN = my_id
        _STATE.update({"on": True, "client": ip, "error": "",
                       "since": time.time(), "frames": 0})
        _RECENT.clear()
    buf = b""
    try:
        while True:
            if not _lic_ok():        # v0.28：授权中途失效就断开这条推流
                break
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
            while len(buf) >= 4:
                n = struct.unpack(">I", buf[:4])[0]
                if n <= 0 or n > MAX_FRAME:
                    raise ValueError("帧长度异常 %d" % n)
                if len(buf) < 4 + n:
                    break
                _push(buf[4:4 + n])
                buf = buf[4 + n:]
    except Exception as e:
        with _LOCK:
            if _CUR_CONN == my_id:
                _STATE["error"] = str(e)[:80]
    finally:
        try:
            conn.close()
        except Exception:
            pass
        with _LOCK:
            # 只有"当前这条连接"断了才清状态。
            # 手机换链路（USB↔WiFi）时新旧连接会短暂并存，
            # 旧连接的收尾如果无条件清零，就会把新连接刚置上的 on=True 打回 False，
            # 结果帧一直在来、状态却显示"没在推"，ZoomCam 会误判成手机掉了。
            if _CUR_CONN == my_id:
                _STATE["on"] = False
                _STATE["fps"] = 0.0
                _STATE["kbps"] = 0.0
                _RECENT.clear()


def _accept_loop():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("0.0.0.0", PORT))
    except OSError as e:
        # v1.52：端口被 Windows 保留段独占时，别只抛裸 traceback —— 说清原因和治法。
        if getattr(e, "winerror", None) == 10013:
            print(f"[cam_bridge] 端口 {PORT} 被 Windows 保留段独占（WinError 10013），"
                  f"摄像头推流不可用；以管理员运行 tools/fix_port_reserve.bat 后重启看板。")
            return
        raise
    srv.listen(4)
    while True:
        try:
            conn, addr = srv.accept()
        except Exception:
            time.sleep(0.5)
            continue
        if not _lic_ok():            # v0.28：未授权连接直接关掉，不进收帧线程
            try:
                conn.close()
            except Exception:
                pass
            continue
        threading.Thread(target=_serve_conn, args=(conn, addr), daemon=True).start()


def start():
    threading.Thread(target=_accept_loop, daemon=True).start()


def status():
    with _LOCK:
        d = dict(_STATE)
    return d


def frame():
    """最新一帧；还没有就返回 None"""
    with _LOCK:
        return _LATEST


def mjpeg_iter(should_stop=None):
    """MJPEG 分片生成器，OBS / 浏览器都能直接吃"""
    last = -1
    idle = 0.0
    while True:
        if should_stop and should_stop():
            return
        with _LOCK:
            seq, jpeg = _SEQ, _LATEST
        if jpeg is not None and seq != last:
            last = seq
            idle = 0.0
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
        else:
            time.sleep(0.02)
            idle += 0.02
            if idle > 20:        # 20 秒没新帧就断开，让 OBS 自己重连
                return
