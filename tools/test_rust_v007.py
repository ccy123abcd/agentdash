# -*- coding: utf-8 -*-
"""Rust r0.07 闸门：托盘 / 配对确认 / 自启 / 端口修复 / 看门狗。

不弹 MessageBox、不写注册表、不触发 UAC：
  · 静态检查 Win32 托盘、自启、端口修复脚本、watchdog 关键路径；
  · 运行时关掉 tray + watchdog，验证 /api/pair 仍能走本地 confirm 不卡死；
  · --watchdog-check 在服务在/不在时分别回 healthy=true/false；
  · Python 生产版 8865/8868/8869 一律不碰。
托盘真正可见、右键菜单、UAC 与注册表写入由用户自用验收，本闸门不冒充。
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
HTTP_PORT = 19981
CAM_PORT = 19982
MIC_PORT = 19983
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


def http(path, token=None, data=None):
    url = BASE + path
    headers = {}
    if token:
        headers["X-Token"] = token
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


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


def env_for_server():
    env = dict(os.environ)
    env["AGENTDASH_RUST_PORT"] = str(HTTP_PORT)
    env["AGENTDASH_RUST_CAM_PORT"] = str(CAM_PORT)
    env["AGENTDASH_RUST_MIC_PORT"] = str(MIC_PORT)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    env["AGENTDASH_RUST_SINK"] = "off"
    return env


def watchdog_check():
    r = subprocess.run([EXE, "--watchdog-check"], cwd=RUST, env=env_for_server(),
                       capture_output=True, text=True, timeout=15)
    return r.returncode, (r.stdout or "").strip()


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.07 托盘/看门狗闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary()
        return
    chk("可执行文件存在", True)

    tray_src = open(os.path.join(RUST, "src", "tray.rs"), encoding="utf-8").read()
    wd_src = open(os.path.join(RUST, "src", "watchdog.rs"), encoding="utf-8").read()
    api_src = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    main_src = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    bat = os.path.join(RUST, "tools", "fix_port_reserve_rust.bat")
    launch = os.path.join(RUST, "启动Rust验证版.bat")

    chk("托盘用顶层窗口 + Shell_NotifyIconW",
        "CreateWindowExW" in tray_src and "Shell_NotifyIconW" in tray_src
        and "NIM_DELETE" in tray_src)
    chk("右键菜单与气泡通知都在",
        "TrackPopupMenu" in tray_src and "show_balloon" in tray_src)
    chk("配对确认走 MessageBox，不静默放行",
        "MessageBoxW" in tray_src and "pair_auth::confirm" in tray_src)
    chk("Explorer 重启重建图标 + 提权消息放行",
        "TaskbarCreated" in tray_src and "ChangeWindowMessageFilterEx" in tray_src)
    chk("自启用独立 Run 名，不碰 Python AgentDash",
        'RUN_NAME: &str = "AgentDashRust"' in tray_src
        and "autostart_value_is_rust_only" in tray_src)
    chk("闸门能关托盘，避免弹窗/注册表副作用",
        "AGENTDASH_RUST_TRAY" in tray_src
        and "AGENTDASH_RUST_NO_WATCHDOG" in wd_src)
    chk("配对请求接入托盘确认", "crate::tray::request_confirm" in api_src)
    chk("三种启动模式都在",
        "--watchdog-loop" in main_src and "--watchdog-check" in main_src
        and '"--server"' in main_src)
    chk("watchdog 命名互斥 + 脱离作业对象",
        "try_lock" in wd_src and "CREATE_BREAKAWAY_FROM_JOB" in wd_src)
    chk("端口修复脚本存在且走 UAC",
        os.path.isfile(bat) and "runas" in open(bat, encoding="utf-8", errors="replace").read()
        and "netsh int ipv4 set dynamicport" in open(bat, encoding="utf-8", errors="replace").read())
    chk("Rust 启动脚本打开托盘且动态读版本",
        os.path.isfile(launch)
        and "AGENTDASH_RUST_TRAY=1" in open(launch, encoding="utf-8", errors="replace").read()
        and "VERSION" in open(launch, encoding="utf-8", errors="replace").read())

    rust_ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    chk("Rust 版本线独立 r0.xx", rust_ver.startswith("r0."), rust_ver)

    env = env_for_server()
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ready = wait_until(lambda: http("/api/ping")[0] == 200, 5)
        chk("Rust 服务就绪（托盘/看门狗已关）", ready)
        if not ready:
            summary()
            return
        st, body = http("/api/ping")
        chk("/api/ping 版本与 rust/VERSION 一致",
            st == 200 and rust_ver in body, body[:120])

        # 托盘关掉时，配对必须仍能走 confirm 接口，不能卡在 MessageBox。
        st, _ = http("/api/pair/open")
        chk("本机可开配对窗口", st == 200)
        st, body = http("/api/pair")
        d = json.loads(body) if st == 200 else {}
        nonce = d.get("poll", "")
        chk("托盘关闭时配对请求不阻塞", st == 200 and d.get("pending") is True
            and bool(nonce), body[:140])
        st, body = http("/api/pair/confirm", data={"nonce": nonce, "allow": True})
        chk("本地 confirm 仍可用", st == 200 and json.loads(body).get("ok") is True,
            body[:120])
        st, body = http("/api/pair?poll=" + nonce)
        chk("确认后能取到 token", st == 200 and bool(json.loads(body).get("token")),
            body[:120])
        http("/api/pair/close")

        rc, out = watchdog_check()
        chk("--watchdog-check 服务在时 healthy=true", rc == 0 and "healthy=true" in out,
            "rc=%s out=%s" % (rc, out))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        time.sleep(0.3)

    rc, out = watchdog_check()
    chk("--watchdog-check 服务不在时 healthy=false", rc == 1 and "healthy=false" in out,
        "rc=%s out=%s" % (rc, out))

    # 并行隔离：Rust 闸门不能改变 Python 端口状态。
    # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
    # 也不允许 Rust 抢占/顶掉它。
    for port in (8865, 8868, 8869):
        now = py_port_open(port)
        chk("Python 版 %d 状态未被 Rust 改变" % port,
            now == PY_PORTS_BEFORE[port],
            "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))

    summary()


if __name__ == "__main__":
    main()
