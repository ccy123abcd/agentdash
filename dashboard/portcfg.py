# -*- coding: utf-8 -*-
"""看板端口解析（v1.52）

为什么需要这个模块
------------------
Windows 的「动态端口范围」一旦被压小（注册表 MaxUserPort），Hyper-V / WSL /
winnat 就会从这一段里切走好几块做**保留段**（`netsh int ipv4 show
excludedportrange protocol=tcp` 能看到）。落在保留段里的端口连 bind 都绑不上，
报 **WinError 10013**，跟「被别的程序占了」（10048）完全是两码事：

  · 10048 → 关掉那个程序就好；
  · 10013 → 重启一万次也没用，只能改系统设置（要管理员）或换端口。

本机就是这样：保留段 8806–9405 把 8865 / 8866 / 8868 / 8869 全吞了。

策略
----
1. 8865 能绑就用 8865 —— 绝大多数机器走这条，行为跟以前一模一样，零变化。
2. 绑不上就按 `ALT_PORTS` 顺序找一个能绑的，结果写进 `dashboard/.port`。
   server / watchdog / tray 都从**同一个文件**读，保证三方认的是同一个端口，
   不会出现「服务在 18865、托盘还在敲 8865」这种互相打架。
3. 手机端不用改：UDP 发现协议本来就是 `AGENTDASH!<ip>:<port>`，服务端回的
   就是实际端口，手机 `base = "http://" + addr` 自动跟随，**不用重装 APK**。

ALT_PORTS 为什么选 15001 以上
----------------------------
Windows 默认动态端口是 49152–65535，本机被改成 1024–15000。也就是说
**15001–49151 这一段在任何配置下都不会被系统当临时端口分出去**，也不会
被 Hyper-V 从动态段里切走。放这里的端口最稳，不会被"借用后收不回"。

治本仍是：以管理员运行 `tools/fix_port_reserve.bat`，把动态端口范围恢复默认
（49152 / 16384）并重启 winnat，保留段自然消失，8865 就回来了。本模块只是
让"没管理员权限"的用户也能先把看板用起来。
"""
import os
import socket

BASE = 8865

# 15001–49151 是「静态端口段」，不会被动态端口段抢，也不会被保留段切走。
# 顺序有意义：越靠前越优先，挑的都是不容易撞车的号。
ALT_PORTS = (18865, 28865, 38865, 15001, 25001)

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".port")


def _env_port():
    """显式指定端口（排查用）：AGENTDASH_PORT=15001。优先级最高。"""
    try:
        p = int((os.environ.get("AGENTDASH_PORT") or "").strip())
        return p if 1 <= p <= 65535 else None
    except Exception:
        return None


def _read_state():
    try:
        with open(STATE, "r") as f:
            p = int((f.read() or "").strip())
        return p if 1 <= p <= 65535 else None
    except Exception:
        return None


def save(port):
    """把**实际绑成功**的端口记下来，供 watchdog / tray 读取。

    只由 server.py 在 bind 成功之后调用 —— 没绑成功就写，等于骗自己人。
    端口是 8865（默认值）时删掉文件，保持"没有覆盖"的干净状态。
    """
    try:
        if int(port) == BASE:
            if os.path.exists(STATE):
                os.remove(STATE)
            return
        with open(STATE, "w") as f:
            f.write(str(int(port)))
    except Exception:
        pass


def read():
    """当前**应该**用的端口（不探测，随时可调）。

    watchdog 每轮巡检、tray 探活都用它，这样服务换端口后它们立刻跟上。
    """
    return _env_port() or _read_state() or BASE


def bindable(port):
    """能不能在 0.0.0.0:port 上 bind。绑上立刻释放，不占端口、不改状态。

    返回 (ok, winerror)。winerror 只在失败时有值，用来区分 10013 / 10048。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", int(port)))
        return True, None
    except OSError as e:
        return False, getattr(e, "winerror", None)
    except Exception:
        return False, None
    finally:
        try:
            s.close()
        except Exception:
            pass


def resolve():
    """挑一个真正能用的端口，返回 (port, source)。

    port 为 None 表示候选全都不行（这种时候该报"端口全被占"，别假装成功）。
    source 只用于日志：env / base / state / alt / none。
    """
    env = _env_port()
    if env:
        return env, "env"

    ok, _ = bindable(BASE)
    if ok:
        return BASE, "base"

    # 上次用过的端口优先 —— 换端口频率越低越好（书签、手机端缓存都稳）
    saved = _read_state()
    if saved and saved != BASE:
        ok, _ = bindable(saved)
        if ok:
            return saved, "state"

    for p in ALT_PORTS:
        if p in (BASE, saved):
            continue
        ok, _ = bindable(p)
        if ok:
            return p, "alt"

    return None, "none"


def reserved_hint():
    """8865 是不是被 Windows 保留段独占（10013）。给 UI / 日志说人话用。"""
    ok, err = bindable(BASE)
    return (not ok) and err == 10013
