#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""手机 adb 连接自检 + 自动接入（一条命令，不再现找现猜）。

为什么有这个脚本 —— 用户 2026-12-03 原话：「ADB 为什么不一次修好？好几次都出问题了」。
根因不是 adb 坏了，是每次都在做重复的猜测：
  ① 现找 adb 路径（其实一直在仓库根 platform-tools/adb.exe）
  ② 现问手机 IP（其实电脑端 /api/mic/status 的 client 字段就是它）
  ③ 现猜端口（5555 只是老式 adb tcpip 的默认值，Android 11+ 无线调试是随机端口）
把这三件事固化成脚本，以后只跑这一条：

    runtime/python/python.exe tools/adb_dev.py           # 自检 + 自动接入
    runtime/python/python.exe tools/adb_dev.py --shell "dumpsys package com.agentdash.app | grep versionName"

退出码：0 = 有可用设备（已打印 serial）；1 = 没有设备（已打印缺哪一步）。

本机已固化的事实（踩过的坑，别再重复）：
- adb 在**仓库根** `platform-tools/adb.exe`。不要去 `E:/AndroidDev` 找 —— 那是 sdk/jdk/bundletool，
  没有 platform-tools；`runtime/` 下也没有。
- 手机 IP **不用问用户**：8865 的 `/api/mic/status` 里 `client` 就是手机地址（麦克风在推时必有）。
  摄像头没开时也能拿到，因为 mic 常开。
- 端口：Android 11+ 的「无线调试」是随机端口，必须 `adb pair` 配对后才出现在 `adb mdns services`；
  5555 只在老式 `adb tcpip 5555` 下有效。脚本先扫 mdns，再试 5555，都不行才让人去开配对。
- `adb shell` 传路径必须加 `MSYS_NO_PATHCONV=1`，否则 Git Bash 把 `/sdcard/x` 改写成 `C:/...`。
- Pixel 用 `input keyevent 26` 唤醒（`KEYCODE_WAKEUP` 叫不醒），解锁 PIN 在
  `~/.workbuddy-ai/memory/device-pin.md`（不进仓库）。
- 本机安全策略会拦 Add-Type / COM，别指望 PowerShell 的 .NET 方案。
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 唯一权威路径在前，其余只是历史残留的兜底（staged/dist 里的是给安装包用的，别用）
ADB_CANDIDATES = [
    os.path.join(ROOT, "platform-tools", "adb.exe"),
    os.path.join(ROOT, "platform-tools", "adb"),
]


def adb_server_port():
    """本项目的 adb server 端口 —— 这一条是最容易栽的坑。

    `dashboard/adb_port.py` 把 `ANDROID_ADB_SERVER_PORT` 设成 **15037**，
    原因是 5037 落在 Windows 的保留端口段里（Hyper-V/WinNAT），起 server 会失败。
    整个项目（托盘 / mic_bridge / autoinstall / wake）都用 15037，
    所以命令行**必须**跟着用 15037 —— 用默认 5037 会连到一个空的 server，
    `adb devices` 永远是空列表，看起来像「手机没插」。

    值从 adb_port.py 读，不在这里写第二份常量（写死两份迟早对不上）。
    """
    env = os.environ.get("ANDROID_ADB_SERVER_PORT")
    if env and env.strip().isdigit():
        return env.strip()
    p = os.path.join(ROOT, "dashboard", "adb_port.py")
    if os.path.isfile(p):
        try:
            m = re.search(r'^PORT\s*=\s*["\'](\d+)["\']',
                          open(p, encoding="utf-8").read(), re.M)
            if m:
                return m.group(1)
        except Exception:  # noqa: BLE001
            pass
    return "5037"

API = "http://127.0.0.1:8865/api/"


def out(msg=""):
    print(msg, flush=True)


def find_adb():
    for p in ADB_CANDIDATES:
        if os.path.isfile(p):
            return p
    # 最后才看 PATH（有些环境装了独立 platform-tools）
    from shutil import which
    w = which("adb")
    return w


def run(adb, *args, timeout=30):
    """跑 adb，返回 (rc, stdout+stderr)。统一吞掉编码问题。"""
    try:
        p = subprocess.run([adb] + list(args), capture_output=True, timeout=timeout)
        txt = (p.stdout or b"") + (p.stderr or b"")
        return p.returncode, txt.decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def devices(adb, port):
    """返回 [(serial, state)]，已过滤空行。端口必须显式传（见 adb_server_port）。"""
    rc, txt = run(adb, "-P", str(port), "devices")
    rows = []
    for line in txt.splitlines()[1:]:
        line = line.strip()
        if not line or "\t" not in line:
            continue
        serial, state = line.split("\t", 1)
        rows.append((serial.strip(), state.strip()))
    return rows


def phone_ip_from_dashboard():
    """从电脑端拿手机 IP —— 这是最可靠的一条，不用问用户。

    mic/status 的 client 是手机发流时的源地址；麦克风常开，所以通常拿得到。
    """
    cfg = os.path.join(ROOT, "dashboard", "apps.json")
    if not os.path.isfile(cfg):
        return None, "dashboard/apps.json 不存在（没配置过？）"
    try:
        token = json.load(open(cfg, encoding="utf-8")).get("token", "")
    except Exception as e:  # noqa: BLE001
        return None, "apps.json 读不了: %s" % e
    try:
        req = urllib.request.Request(API + "mic/status", headers={"X-Token": token})
        d = json.loads(urllib.request.urlopen(req, timeout=6).read())
    except Exception as e:  # noqa: BLE001
        return None, "8865 没响应（%s）—— 服务没起就不知道手机 IP" % e
    ip = (d.get("client") or "").strip()
    if not ip:
        return None, "mic/status 的 client 是空的（手机没在推流）"
    return ip, "从 /api/mic/status 拿到 %s" % ip


def mdns_candidates(adb, port):
    """扫无线调试服务。开了「无线调试」的手机在这里会出现 _adb-tls-connect。"""
    rc, txt = run(adb, "-P", str(port), "mdns", "services", timeout=20)
    found = []
    for line in txt.splitlines():
        m = re.search(r"(_adb-tls-connect\._tcp)\s+(\S+)", line)
        if m:
            found.append(m.group(2).rstrip("."))
        m2 = re.search(r"(_adb\._tcp)\s+(\S+)", line)
        if m2:
            found.append(m2.group(2).rstrip("."))
    return found


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    adb = find_adb()
    if not adb:
        out("[X] 找不到 adb。期望在 %s" % ADB_CANDIDATES[0])
        out("    仓库根 platform-tools/ 是不是被删了？git checkout -- platform-tools")
        return 1
    port = adb_server_port()
    os.environ["ANDROID_ADB_SERVER_PORT"] = port   # 子进程（含 adb server）继承
    out("[1] adb: %s" % adb)
    out("[2] server 端口: %s（取自 dashboard/adb_port.py，5037 在 Windows 保留段里用不了）" % port)

    # ---- USB / 已连接 ----
    rows = devices(adb, port)
    ready = [s for s, st in rows if st == "device"]
    out("[3] adb devices: %s" % (", ".join("%s(%s)" % r for r in rows) if rows else "空"))
    if ready:
        out("[OK] 设备可用: %s" % ready[0])
        _maybe_shell(adb, ready[0])
        return 0

    unauth = [s for s, st in rows if st == "unauthorized"]
    if unauth:
        out("[!] 设备连上了但未授权: %s" % ", ".join(unauth))
        out("    手机上会弹「允许 USB 调试吗」，勾「一律允许」再点允许。")
        return 1

    # ---- 无线兜底：先 mdns，再已知 IP ----
    cands = mdns_candidates(adb, port)
    out("[4] mdns 无线调试服务: %s" % (", ".join(cands) if cands else "无"))

    ip, why = phone_ip_from_dashboard()
    out("[5] 手机 IP: %s" % (why if not ip else why))

    targets = list(cands)
    if ip:
        targets.append("%s:5555" % ip)  # 老式 adb tcpip，失败无妨
    for t in targets:
        rc, txt = run(adb, "-P", str(port), "connect", t, timeout=20)
        if "connected" in txt.lower() and "cannot" not in txt.lower():
            if any(st == "device" for _, st in devices(adb, port)):
                out("[OK] 无线接入成功: %s" % t)
                return 0
        out("    %s → %s" % (t, txt.splitlines()[0] if txt else "无输出"))

    # ---- 都不行：说清人要做哪一步 ----
    out()
    out("[X] 没有可用设备。缺的是手机侧的一步（我这边做不了）：")
    out("    A) 插 USB 线 —— 最快。手机上「允许 USB 调试」，勾「一律允许」。")
    out("    B) 无线：开发者选项 → 无线调试 → 打开 → 「使用配对码配对设备」，")
    out("       把屏幕上的 配对码 和 端口 发我，我跑：")
    out("       %s pair <手机IP>:<配对端口>" % os.path.basename(adb))
    out("       （配对成功后无线端口是随机的，别再硬试 5555）")
    if ip:
        out("       手机 IP 已知: %s" % ip)
    return 1


def _maybe_shell(adb, serial):
    """给了 --shell "..." 就顺手执行，省一次调用。"""
    if len(sys.argv) >= 3 and sys.argv[1] == "--shell":
        cmd = sys.argv[2]
        env = dict(os.environ, MSYS_NO_PATHCONV="1")
        p = subprocess.run([adb, "-P", os.environ.get("ANDROID_ADB_SERVER_PORT", "5037"),
                            "-s", serial, "shell", cmd],
                           capture_output=True, env=env, timeout=120)
        sys.stdout.write((p.stdout or b"").decode("utf-8", "replace"))
        sys.stdout.write((p.stderr or b"").decode("utf-8", "replace"))
        out("[exit %d]" % p.returncode)


if __name__ == "__main__":
    sys.exit(main())
