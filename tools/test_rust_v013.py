# -*- coding: utf-8 -*-
"""Rust r0.13 闸门：多媒体页「媒体键 + 音量 + 静音」必须真写到系统，不是前端本地态。

事故来源：r0.12 真机自测，上一首/播放/下一首只改前端图标，音量条和静音按钮无反应。
根因是 Rust /api/media 仍是 not_implemented，/api/stats.audio 写死 ok:false/vol:0/mute:true。
Python 版 dashboard/server.py::do_media() 是真实现（keybd_event 媒体键 + WASAPI
IAudioEndpointVolume 读写默认播放设备音量）——本版把它平移到 Rust，零新增依赖。

本闸门：
  · 静态锁住 media.rs 存在、Cargo.toml 开了 Win32_System_Com/Media_Audio/KeyboardAndMouse；
  · 静态锁住 api.rs 的 /api/media 已接 media_json、stats.audio 不再写死占位；
  · 隔离端口起 Rust，校验 /api/stats.audio 是真结构（ok/vol 0..100/mute bool）；
  · POST /api/media：未知 action 被拒、音量「写回当前值」幂等成功、错误 token 403；
  · 不发媒体键、不切静音（避免闸门改用户系统状态）；
  · Python 三端口前后不变、改动文件隐私扫描零命中（源码里不许有开发机 IP）。
"""
import json
import os
import re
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
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
HTTP_PORT = 20003
DISCOVER_PORT = 20004
FAKE_TOKEN = "gate-r013-token"
PY_PORTS = (8865, 8868, 8869)
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def port_open(port):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def http(path, token=FAKE_TOKEN, method="GET", body=None):
    data = None
    headers = {"X-Token": token}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (HTTP_PORT, path),
        headers=headers, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def wait_until(fn, seconds=8.0):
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
    print("=== Rust r0.13 媒体键/音量/静音闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.13", bool(m) and int(m.group(1)) >= 13, ver)

    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    media_path = os.path.join(RUST, "src", "media.rs")
    chk("media.rs 存在", os.path.isfile(media_path))
    media = open(media_path, encoding="utf-8").read()
    cargo = open(os.path.join(RUST, "Cargo.toml"), encoding="utf-8").read()

    chk("Cargo 开了 Win32_System_Com", "Win32_System_Com" in cargo)
    chk("Cargo 开了 Win32_Media_Audio", "Win32_Media_Audio" in cargo)
    chk("Cargo 开了 KeyboardAndMouse", "Win32_UI_Input_KeyboardAndMouse" in cargo)
    chk("api.rs /api/media 接了 media_json",
        'p == "/api/media"' in api and "crate::media::media_json" in api)
    chk("api.rs 不再把 media 标为 not_implemented",
        '"/api/media" => not_implemented("media")' not in api)
    chk("stats.audio 不再写死占位",
        '\\\"audio\\\":{{\\\"ok\\\":false,\\\"vol\\\":0,\\\"mute\\\":true}}' not in api
        and "crate::media::collect()" in api)
    chk("media.rs 用 WASAPI 音量接口",
        all(h in media for h in ("IID_IAUDIOENDPOINTVOLUME", "get_scalar", "set_scalar",
                                 "get_mute", "set_mute", "CoCreateInstance")))
    chk("media.rs 有媒体键映射",
        all(h in media for h in ("VK_MEDIA_PLAY", "VK_MEDIA_NEXT", "VK_MEDIA_PREV",
                                 "keybd_event")))
    chk("media.rs 音量写有串行锁", "AUDIO_LOCK" in media and "Mutex" in media)
    chk("media.rs 不缓存 COM 接口（每次现取）", "open_endpoint" in media
        and "线程绑定" in media)

    py_before = {p: port_open(p) for p in PY_PORTS}

    with tempfile.TemporaryDirectory(prefix="agentdash-r013-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>r013 gate</body>")
        json.dump({"token": FAKE_TOKEN}, open(os.path.join(dash, "apps.json"), "w", encoding="utf-8"))

        env = dict(os.environ)
        env.update({
            "AGENTDASH_RUST_PORT": str(HTTP_PORT),
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_DISCOVER_PORT": str(DISCOVER_PORT),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_RUST_SINK": "off",
            "AGENTDASH_RUST_BRIDGE": "0",
        })
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))
            st, body = http("/api/stats")
            chk("/api/stats 返回 200", st == 200, body[:120])
            if st != 200:
                summary()
                return
            d = json.loads(body)
            audio = d.get("audio")
            chk("audio 是真结构而非占位",
                isinstance(audio, dict) and audio.get("ok") is True,
                repr(audio))
            if isinstance(audio, dict):
                chk("audio.vol 是 0..100 整数",
                    isinstance(audio.get("vol"), int) and 0 <= audio["vol"] <= 100,
                    repr(audio.get("vol")))
                chk("audio.mute 是布尔", isinstance(audio.get("mute"), bool),
                    repr(audio.get("mute")))

            # 未知 action：必须被拒且不产生副作用。
            st, body = http("/api/media", method="POST", body={"action": "bogus", "value": 0})
            chk("/api/media 未知 action 返回 200", st == 200, body[:160])
            if st == 200:
                j = json.loads(body)
                chk("未知 action ok=false", j.get("ok") is False, repr(j.get("ok")))
                chk("未知 action msg=unknown action", j.get("msg") == "unknown action",
                    repr(j.get("msg")))
                chk("/api/media 回带 audio 结构",
                    isinstance(j.get("audio"), dict) and "vol" in j["audio"],
                    repr(j.get("audio")))

            # 幂等音量写入：写回当前值，验证真写到系统且不改变用户音量。
            cur = audio.get("vol") if isinstance(audio, dict) else 0
            st, body = http("/api/media", method="POST",
                            body={"action": "vol", "value": cur})
            chk("/api/media vol 幂等写入返回 200", st == 200, body[:160])
            if st == 200:
                j = json.loads(body)
                chk("vol 写入 ok=true", j.get("ok") is True, repr(j.get("ok")))
                chk("vol 写入后 audio.vol 与写入值一致",
                    isinstance(j.get("audio"), dict) and j["audio"].get("vol") == cur,
                    "wrote=%s got=%s" % (cur, (j.get("audio") or {}).get("vol")))
                chk("vol 写入后 mute 未被改动",
                    (j.get("audio") or {}).get("mute") == (audio or {}).get("mute"),
                    "before=%s after=%s" % ((audio or {}).get("mute"),
                                            (j.get("audio") or {}).get("mute")))

            # 错误 token 仍 403。
            st, _ = http("/api/media", token="wrong-token", method="POST",
                         body={"action": "vol", "value": 50})
            chk("鉴权仍生效：错误 token 403", st == 403, str(st))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            log.close()
            time.sleep(0.2)

    py_after = {p: port_open(p) for p in PY_PORTS}
    chk("Python 三端口状态未被闸门改变", py_before == py_after,
        "before=%s after=%s" % (py_before, py_after))

    scan_files = [
        media_path,
        os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "src", "main.rs"),
        os.path.join(RUST, "Cargo.toml"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run(
        [PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-200:] + scan.stderr[-200:])
    summary()


if __name__ == "__main__":
    main()
