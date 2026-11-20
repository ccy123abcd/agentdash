# -*- coding: utf-8 -*-
"""v0.39：统一 adb daemon 的本机控制端口，绕开 Windows 保留段。

adb.exe 分两半：客户端先连本机回环 127.0.0.1:<PORT> 上的 adb daemon，
再由 daemon 走 USB 跟手机通信。Windows（Hyper-V / WSL / 虚拟机平台之类）
会预留一批 TCP 端口不许普通程序绑定，本机实测预留了 4990-5089，
adb 默认的 **5037 正在里面** → daemon 绑不上 → 托盘跳「USB 共享设置」页、
自动装 APK、看门狗自动开 tethering、读手机电量全部失效；重启电脑不会重算。

改名到 15037 只是换「本机内部碰头的门牌号」：
  · 不变：8865 看板端口、8869 媒体 forward 端口、手机 APP / USB 调试授权、
    USB 网络共享本身、路由器 / 防火墙。
  · 15037 已确认不在保留段、也没被占用；实测 `daemon started successfully`
    并能列出手机 Pixel 3 XL。

用法：每个会调用 adb 的进程/模块入口 `import adb_port`（本模块 import 时即写
os.environ，subprocess.run 默认继承，所以现有 adb 调用一行都不用改）。
**改端口只改这一处**，别在某个文件里单独写死，否则会出现
「托盘菜单好了但看门狗还是坏的」这种半吊子状态。

注意：改的是进程环境变量，已经跑着的进程不会重读 —— 发版后必须重启托盘 /
看门狗 / 服务（最省事是重启电脑），只点「重启服务」只覆盖 8865。
"""
import os
import subprocess

PORT = "15037"

# 强制覆盖：外部若残留 5037 也以这里为准，保证各进程连的是同一个 daemon。
os.environ["ANDROID_ADB_SERVER_PORT"] = PORT


def _detect_serial():
    """v0.47：挑出唯一的物理机序列号，排除 emulator-*。

    本机曾同时挂着 Hermes 的 emulator-5582，导致所有 adb 命令报
    `more than one device/emulator`：托盘跳 USB 设置页失败、看门狗下
    RNDIS 失败。这里在 import 时探测一次，选中物理机写进 ANDROID_SERIAL，
    之后所有 `[ADB, ...]` 调用自动锁定它，不用改每个调用点。
    真机离线时返回 None（不写环境变量），保持原样不猜测。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    adb = os.path.join(os.path.dirname(here), "platform-tools", "adb.exe")
    if not os.path.exists(adb):
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        out = subprocess.run([adb, "devices"], capture_output=True, timeout=8,
                             creationflags=flags).stdout.decode("utf-8", "ignore")
    except Exception:
        return None
    serials = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and not parts[0].startswith("emulator-"):
            serials.append(parts[0])
    # 只有唯一一台物理机才锁定；多于一台时不敢猜，交给用户
    return serials[0] if len(serials) == 1 else None


_serial = _detect_serial()
if _serial:
    os.environ["ANDROID_SERIAL"] = _serial

# 显式调用时也可带上，给需要精确指定设备的调用点备用。
def adb_cmd(adb_path, *args):
    """返回完整 adb 命令；有物理机时插入 -s，避免模拟器抢命令。"""
    cmd = [adb_path]
    if _serial:
        cmd += ["-s", _serial]
    return cmd + list(args)


def adb_env():
    """给显式传 env 的调用点留的备用接口（当前代码都靠继承，不必改）。"""
    env = os.environ.copy()
    env["ANDROID_ADB_SERVER_PORT"] = PORT
    return env
