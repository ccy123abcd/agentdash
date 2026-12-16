#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.19 闸门：验证 exe 启动器用 CreateProcessW + cwd=exe 目录，
修掉「OBS 打开了又弹 Failed to find locale/en-US.ini」的问题。

不硬编码任何本机路径：OBS target 从已安装的真实 apps.json 运行时读取；
若本机没有该应用或不是 Windows，则相关断言标记 SKIP，不冒充通过。
隔离：临时 apps/events/logs/license/update state + 独立端口，不碰生产服务。
"""
import ctypes
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
INSTALLED_APPS = os.path.join(
    os.environ.get("LOCALAPPDATA", ""),
    "AgentDashRust", "r0.18", "AgentDash-Rust-r0.18", "dashboard", "apps.json")
TOKEN = "gate-token-not-real"
OK = FAIL = SKIP = 0
IS_WIN = sys.platform == "win32"


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def skip(name, why):
    global SKIP
    SKIP += 1; print("SKIP", name, why)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class PE(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def pids_of(name):
    k = ctypes.windll.kernel32
    h = k.CreateToolhelp32Snapshot(0x2, 0)
    e = PE(); e.dwSize = ctypes.sizeof(PE); out = []
    if k.Process32FirstW(h, ctypes.byref(e)):
        while True:
            if e.szExeFile.lower() == name.lower(): out.append(e.th32ProcessID)
            if not k.Process32NextW(h, ctypes.byref(e)): break
    k.CloseHandle(h)
    return out


def error_windows_of(pids):
    """枚举属于这些 pid 的可见窗口，返回标题里有 Error 的窗口数。"""
    U = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    u = ctypes.windll.user32
    pset = set(pids); found = []
    def cb(h, l):
        pid = wintypes.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value in pset and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(300); u.GetWindowTextW(h, b, 300)
            if b.value: found.append(b.value)
        return True
    u.EnumWindows(U(cb), 0)
    return [t for t in found if t.strip().lower() in ("error", "错误") or "error" in t.lower()[:12]]


def kill_all(name):
    for p in pids_of(name):
        subprocess.run(["taskkill", "/PID", str(p), "/F"], capture_output=True)


def read_obs_target():
    try:
        cfg = json.load(open(INSTALLED_APPS, encoding="utf-8"))
        for a in cfg.get("apps", []):
            if a.get("id") == "obs" and a.get("type") == "exe":
                t = a.get("target", "")
                if os.path.isfile(t): return t, a.get("proc", "obs64.exe")
    except Exception:
        pass
    return None, None


def main():
    global OK, FAIL
    print("== r0.19 launch-cwd gate ==")
    check("exe 已构建", os.path.isfile(EXE))
    if not IS_WIN:
        skip("exe cwd 启动", "非 Windows")
        return

    obs, proc = read_obs_target()
    if not obs:
        skip("OBS exe cwd 启动无报错", "本机未安装配置中的 OBS（apps.json 无有效 obs target）")
        print("RESULT pass=%d fail=%d skip=%d" % (OK, FAIL, SKIP))
        return

    # 干净起点：关掉 OBS、清 sentinel 锁
    kill_all(proc)
    sentinel = os.path.join(os.environ.get("APPDATA", ""), "obs-studio", ".sentinel")
    for f in glob.glob(os.path.join(sentinel, "run_*")):
        try: os.remove(f)
        except Exception: pass

    td = tempfile.mkdtemp(prefix="v019-")
    port = free_port()
    apps = os.path.join(td, "apps.json")
    cfg = {"token": TOKEN, "apps": [
        {"id": "obs", "name": "obs", "type": "exe", "target": obs, "proc": proc}]}
    with open(apps, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    env = os.environ.copy()
    env.update({
        "AGENTDASH_DASHBOARD_DIR": os.path.join(RUST, "..", "dashboard"),
        "AGENTDASH_RUST_CONFIG_PATH": apps,
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "events.jsonl"),
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_LICENSE_STATE": os.path.join(td, "license.json"),
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "update.json"),
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_TRAY": "off", "AGENTDASH_RUST_NO_WATCHDOG": "1",
    })
    srv = subprocess.Popen([EXE, "--server"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = "http://127.0.0.1:%d" % port
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/api/ping", timeout=0.3); break
            except Exception: time.sleep(0.1)
        req = urllib.request.Request(
            base + "/api/launch?k=" + TOKEN,
            data=json.dumps({"id": "obs"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        code = -1; body = b""
        try:
            with urllib.request.urlopen(req, timeout=5) as r: code, body = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, body = e.code, e.read()
        check("POST /api/launch 返回 200", code == 200, (code, body[:120]))
        check("返回体 ok:true", b'"ok":true' in body, body[:120])

        # 等 OBS 起来（最多 15s），期间反复看 Error 窗口
        spawned = []
        errs = []
        for _ in range(30):
            time.sleep(0.5)
            cur = pids_of(proc)
            spawned = [p for p in cur if p not in spawned] or cur
            errs = error_windows_of(cur)
            if cur and len(spawned) >= 1: break
        check("obs64.exe 进程实际启动", len(pids_of(proc)) >= 1, pids_of(proc))
        # 再等一会确认没有延迟弹出的 Error
        time.sleep(2)
        errs = error_windows_of(pids_of(proc))
        check("没有 Failed to find locale 之类 Error 弹窗", len(errs) == 0, errs)
    finally:
        srv.terminate()
        try: srv.wait(timeout=3)
        except Exception: srv.kill()
        kill_all(proc)
        for f in glob.glob(os.path.join(sentinel, "run_*")):
            try: os.remove(f)
            except Exception: pass
        shutil.rmtree(td, ignore_errors=True)

    print("RESULT pass=%d fail=%d skip=%d" % (OK, FAIL, SKIP))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
