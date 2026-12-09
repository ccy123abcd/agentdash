#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
系统级看门狗：负责让 AGENT 看板（server.py）永远活着。

设计目标（对应 2026-11-02 的"看板离线"事故）：
  * 不依赖 WorkBuddy、不依赖托盘 UI、不依赖任何用户对话。
  * 由 Windows 任务计划程序定时调用（建议每分钟一次，"无论是否登录都运行"）。
  * 用 HTTP /api/ping 做健康检查 —— 能识别"进程在但 HTTP 不响应（卡死）"，
    而不只是"进程没了"。这正是原托盘看门狗的缺口。
  * 不健康时：先按命令行精准杀掉 server.py，再脱离父进程独立重新拉起。

典型用法：
  pythonw.exe watchdog.py --once        # 单次检查+必要时重启（任务计划程序用这个）
  pythonw.exe watchdog.py --loop        # 持续监控（自带兜底）
"""
import os
import sys
import time
import argparse
import subprocess
import logging
import urllib.request
import re

# v0.39：所有 adb 调用统一走 15037，绕开 Windows 保留段 4990-5089 里的 5037。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adb_port                                  # noqa: E402  import 时写 os.environ
import portcfg                                   # noqa: E402  v1.52：端口可能自动换

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 项目根
DASH = os.path.join(ROOT, "dashboard")
PYW = os.path.join(ROOT, "runtime", "python", "pythonw.exe")
SERVER = os.path.join(DASH, "server.py")
TRAY = os.path.join(DASH, "tray_v2.py")
ADB = os.path.join(ROOT, "platform-tools", "adb.exe")
# v1.52：不再写死 8865。server 在 8865 被保留段独占时会退到备选端口并写
# dashboard/.port，这里每次都从 portcfg 读，才能跟着服务一起搬家。
PORT = portcfg.read()
HEALTH_TIMEOUT = 4.0

LOG_DIR = os.path.join(ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
logging.basicConfig(
    filename=os.path.join(LOG_DIR, "watchdog.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)
log = logging.getLogger("watchdog")


def port_reserved():
    """v1.52：候选端口**全都**绑不上时返回 True（重启没有意义）。

    以前的版本只判断 8865 有没有被保留段独占（10013）就跳过重启。现在 server
    会自己退到备选端口，所以「8865 绑不上」不再是死局；只有连备选端口都全军
    覆没（或都被别的程序占着）时，才真的不该再 kill/launch 空转。
    """
    port, source = portcfg.resolve()
    if port is not None:
        return False
    log.error("no usable port: base=%d alts=%s all unavailable",
              portcfg.BASE, list(portcfg.ALT_PORTS))
    return True


def is_healthy():
    """HTTP 健康检查：端口通 + /api/ping 回 ok 才算健康。

    v1.52：端口每轮现读 —— 服务换端口后这里要立刻跟上，否则会把好好的服务
    判成「挂了」，然后 kill 掉重启，来回打架。
    """
    url = "http://127.0.0.1:%d/api/ping" % portcfg.read()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "watchdog"})
        # 绕开系统代理：本机 127.0.0.1 走代理会被网关挡成 502
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=HEALTH_TIMEOUT) as r:
            data = r.read().decode("utf-8", "ignore")
        return ("\"ok\"" in data) or ("'ok'" in data)
    except Exception as e:
        log.debug("health probe failed: %r", e)
        return False


def find_server_pids():
    pids = []
    try:
        import psutil
    except Exception:
        return pids
    # v0.48F：只认本项目的 server.py。以前只匹配 "server.py" 字样，同一台机器上
    # 装了第二个版本（自用版 8765 / 产品版 8865）时，会把另一版的服务也算进来，
    # is_split() 判定「劈裂」后 kill_server() 把两边一起杀掉 —— 20 秒一轮无限重启。
    here = os.path.normcase(os.path.dirname(os.path.abspath(SERVER)))
    for p in psutil.process_iter(["pid", "cmdline", "name"]):
        try:
            cl = " ".join(p.info.get("cmdline") or [])
            name = (p.info.get("name") or "").lower()
            if ("server.py" not in cl) or ("python" not in name):
                continue
            if here not in os.path.normcase(cl):
                continue
            pids.append(p.info["pid"])
        except Exception:
            pass
    return pids


def find_tray_pids():
    """v1.49：找本项目的 tray_v2.py 进程。判据跟 find_server_pids 一样严格：
    命令行必须同时含 `tray_v2.py` 和**本项目目录**，别的 pythonw 一个不算。"""
    pids = []
    try:
        import psutil
    except Exception:
        return pids
    here = os.path.normcase(os.path.dirname(os.path.abspath(TRAY)))
    for p in psutil.process_iter(["pid", "cmdline", "name"]):
        try:
            cl = " ".join(p.info.get("cmdline") or [])
            name = (p.info.get("name") or "").lower()
            if ("tray_v2.py" not in cl) or ("python" not in name):
                continue
            if here not in os.path.normcase(cl):
                continue
            pids.append(p.info["pid"])
        except Exception:
            pass
    return pids


_TRAY_COOLDOWN = 30          # 秒：拉起失败时别每 15 秒重试，避免日志刷屏
_last_tray_try = 0.0


def ensure_tray():
    """v1.49：托盘消失时拉起来。它只管托盘自身，不碰 server（服务健康由 once 管）。

    为什么需要：托盘是唯一没人监护的进程 —— 看门狗只拉 server/mic/zoomcam，
    用户点「退出」、进程被作业对象回收、崩溃时托盘就没了，而 HKCU Run 只在登录时生效。
    为什么用 BREAKAWAY：看门狗自己可能是从 WorkBuddy 对话里起的（作业对象），
    普通 Popen 起来的托盘会跟着被回收 —— 必须脱离父作业对象（同 launch_server）。
    """
    global _last_tray_try
    if find_tray_pids():
        return "alive"
    now = time.time()
    if now - _last_tray_try < _TRAY_COOLDOWN:
        return "cooldown"
    _last_tray_try = now
    spawn_log = os.path.join(LOG_DIR, "watchdog-tray-spawn.log")
    attempts = [
        0x01000000 | 0x00000008 | 0x00000200,   # BREAKAWAY | DETACHED | NEW_GROUP
        0x00000008 | 0x00000200,                # DETACHED | NEW_GROUP
        0,
    ]
    for flags in attempts:
        try:
            f = open(spawn_log, "ab", buffering=1)
            f.write(("\n--- tray spawn %s flags=0x%x ---\n"
                     % (time.strftime("%Y-%m-%d %H:%M:%S"), flags)).encode("utf-8"))
            subprocess.Popen([PYW, TRAY], cwd=ROOT,
                             stdout=f, stderr=subprocess.STDOUT,
                             creationflags=flags)
            log.info("launched tray_v2.py (cwd=%s, flags=0x%x)", ROOT, flags)
            time.sleep(2)
            return "relaunched" if find_tray_pids() else "launch-no-process"
        except Exception as e:
            log.warning("tray launch flags=0x%x failed: %r", flags, e)
            continue
    log.error("tray launch failed on all attempts")
    return "failed"


def is_split():
    """v0.47：检测「服务被劈成两半」——多个 server.py 进程并存。

    Windows 上 SO_REUSEADDR 允许重复绑定，休眠恢复 / 托盘+看门狗同时拉起时
    会起出两个进程：TCP 8865 在一个、UDP 8866 在另一个，HTTP 探测仍然 ok，
    但手机广播找到的 IP 落到没有 UDP 监听的进程 -> 时通时断。
    新 server.py 已有独占锁不会再裂；本函数负责清理历史上遗留的分裂态。
    """
    pids = find_server_pids()
    if len(pids) > 1:
        log.warning("server split detected: %d pids %s", len(pids), pids)
        return True
    return False


def kill_server():
    pids = find_server_pids()
    if not pids:
        return 0
    killed = 0
    try:
        import psutil
    except Exception:
        return 0
    for pid in pids:
        try:
            psutil.Process(pid).kill()
            killed += 1
            log.warning("killed stale server pid=%s", pid)
        except Exception as e:
            log.warning("kill pid=%s failed: %r", pid, e)
    return killed


_NO_WIN = 0x08000000          # CREATE_NO_WINDOW，避免 pythonw 下弹黑窗
_last_tether_try = 0.0
# v0.26：原来 60s 节流太长。实测开机后 rndis 第一次下发常不生效，
# 手机↔PC 的网络要拖到开机后 3~4 分钟才通，APP 那段时间就是一片黑。
# 改成跟巡检同频（15s）：设备一在线就试，没生效 15s 后再来一次。
_TETHER_COOLDOWN = 15
# v1.12：手机网络共享三态。auto=沿用 v0.46 的「WiFi 通就不开」；always=手机在线就开；
# never=不自动开（不主动关已开的 RNDIS，避免断掉走 USB 的麦克风）。
_TETHER_MODES = ("auto", "always", "never")


def _usb_tether_mode():
    """v1.12：从 apps.json 读三态设置。watchdog 是独立进程，不共享 server.py
    的内存 CONFIG，必须自己读盘；坏值/缺项一律回落 auto，保持升级前的原行为。"""
    try:
        import json
        with open(os.path.join(DASH, "apps.json"), encoding="utf-8") as f:
            mode = (json.load(f) or {}).get("usb_tether", "auto")
        return mode if mode in _TETHER_MODES else "auto"
    except Exception:
        return "auto"


def ensure_usb_tether(force=False):
    """手机 USB 连着、但 USB 网络共享(RNDIS)没开时，按 apps.json 的 usb_tether
    设置决定是否下发 `svc usb setFunctions rndis`。
    只在确认设备在线且 rndis0 无 IP 时才动手；默认 15s 内不重复，避免 USB 反复枚举。"""
    global _last_tether_try
    mode = _usb_tether_mode()
    if mode == "never":
        # v1.12：只"不自动开"，绝不主动关已开的 RNDIS —— USB 麦克风走 USB_ONLY，
        # 强行关掉会把正在推的麦断掉。要关由用户在手机设置里手动做。
        return
    if not os.path.exists(ADB):
        return
    now = time.time()
    if not force and now - _last_tether_try < _TETHER_COOLDOWN:
        return

    def _run(args, t):
        return subprocess.run([ADB] + args, capture_output=True, timeout=t,
                              creationflags=_NO_WIN).stdout.decode("utf-8", "ignore")

    try:
        devs = _run(["devices"], 10)
    except Exception:
        devs = ""
    if "\tdevice" not in devs:
        # v1.02：adb 通道不通（开机后 USB 调试授权掉了、daemon 没起、或
        # 手机只开 RNDIS 没给 adb）。这时不能用 adb 下发命令，但也不能当成
        # "USB 共享没开" 去瞎折腾。看 Windows 侧 RNDIS 网卡：已经拿到 IP
        # 就说明共享是开的，直接返回；手机端有自发现，会自己找到新网段。
        try:
            import netinfo
            if netinfo.info(force=True).get("usb"):
                log.info("adb offline but Windows RNDIS has IP -> tether already ON, skip")
                return
        except Exception:
            pass
        return                      # 没有 USB 设备，别动
    try:
        ip = _run(["shell", "ip -4 addr show rndis0 2>/dev/null | grep inet"], 10)
    except Exception:
        ip = ""
    if "inet " in ip:
        return                      # 共享已经开着

    if mode == "always":
        # v1.12：用户明确要「手机一连上就共享网络」，跳过 WiFi 探测直接开。
        log.info("usb_tether=always -> skip WiFi probe, open RNDIS")
    else:
        # v0.46：Android 每次开 USB 共享都会随机 rndis0 的 MAC / 网段，Windows 按
        # MAC / 网段认网络，于是每次插拔都新建一个「网络 N」配置文件（本机已到网络 28）。
        # 手机 WiFi 与电脑同网段且能 ping 通时，就不主动开 RNDIS，让看板走 WiFi
        # （实测 2~3 ms，够用）；WiFi 不通才开，保留原来的兜底。
        # 想立刻切回 USB：手机设置里手动开一次「USB 网络共享」即可，watchdog 不会去关它。
        try:
            wip = _run(["shell", "ip -4 addr show wlan0 2>/dev/null | grep inet"], 10)
        except Exception:
            wip = ""
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", wip or "")
        if m:
            pw = m.group(1)
            try:
                p = subprocess.run(["ping", "-n", "1", "-w", "800", pw],
                                   capture_output=True, timeout=4,
                                   creationflags=_NO_WIN)
                if p.returncode == 0:
                    log.info("WiFi path OK (%s) -> skip USB tethering "
                             "(avoid new Windows network profile)", pw)
                    return
            except Exception:
                pass

    _last_tether_try = now
    try:
        _run(["shell", "svc usb setFunctions rndis"], 15)
        log.info("USB tethering was OFF -> issued 'svc usb setFunctions rndis' "
                 "(mode=%s)", mode)
    except Exception as e:
        log.warning("enable usb tether failed: %r", e)


def free_port():
    """清掉抢占端口的占坑进程（典型：adb forward tcp:8865 把 PC 本地端口抢走，
    导致 server 绑不上）。只动非 server.py 的占坑者，绝不杀自己人。

    v1.52：端口现读 —— 服务可能已经搬到备选端口，清错端口等于白忙。
    """
    import psutil
    port = portcfg.read()
    # 1) 先尝试用 adb 撤掉 forward（最干净）
    try:
        subprocess.run([ADB, "forward", "--remove", "tcp:%d" % port],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        pass
    time.sleep(0.5)
    # 2) 若仍有非 server 进程监听，结束它
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status != "LISTEN" or not c.laddr or c.laddr.port != port:
                continue
            pid = c.pid
            if pid in (0, None):
                continue
            try:
                cl = " ".join(psutil.Process(pid).cmdline())
            except Exception:
                continue
            if "server.py" in cl:
                continue
            try:
                psutil.Process(pid).kill()
                log.warning("freed port %d from pid=%s (%s)", port, pid, cl[:80])
            except Exception as e:
                log.warning("kill pid=%s failed: %r", pid, e)
    except Exception as e:
        log.debug("free_port scan skipped: %r", e)


def launch_server():
    """脱离父进程独立拉起 server.py。
    依次尝试：BREAKAWAY+DETACHED+NEW_GROUP → DETACHED+NEW_GROUP → 普通。
    BREAKAWAY 在受限作业对象里会被拒(PermissionError)，必须有降级兜底（托盘同款策略）。"""
    spawn_log = os.path.join(LOG_DIR, "watchdog-spawn.log")
    attempts = [
        0x01000000 | 0x00000008 | 0x00000200,   # BREAKAWAY_FROM_JOB | DETACHED | NEW_PROCESS_GROUP
        0x00000008 | 0x00000200,                # DETACHED | NEW_PROCESS_GROUP
        0,                                       # 普通启动
    ]
    for flags in attempts:
        try:
            f = open(spawn_log, "ab", buffering=1)
            f.write(("\n--- spawn %s flags=0x%x ---\n"
                     % (time.strftime("%Y-%m-%d %H:%M:%S"), flags)).encode("utf-8"))
            subprocess.Popen([PYW, SERVER], cwd=DASH,
                             stdout=f, stderr=subprocess.STDOUT,
                             creationflags=flags)
            log.info("launched server.py (cwd=%s, flags=0x%x)", DASH, flags)
            return True
        except Exception as e:
            log.warning("launch attempt flags=0x%x failed: %r", flags, e)
            continue
    log.error("launch failed on all attempts")
    return False


# 跨进程锁：避免「--loop 看门狗」与「任务计划 --once」在同一时刻都判定
# 不健康、各自 kill+launch，导致起出两个 server.py（两个都健康后看门狗就不再合并，
# 于是长期并存、浪费资源）。持锁者负责重启，另一个并发调用直接跳过。
_LOCK = os.path.join(LOG_DIR, "watchdog.lock")


def _lock_held_by_other():
    try:
        with open(_LOCK, "r") as f:
            pid = int((f.read() or "0").strip() or 0)
    except Exception:
        return False
    if pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return True


def _acquire_lock():
    try:
        fd = os.open(_LOCK, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        if _lock_held_by_other():
            return False
        # 锁文件是僵尸（持有者已死），抢过来
        try:
            os.remove(_LOCK)
        except Exception:
            return False
        try:
            fd = os.open(_LOCK, os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            return False


def _release_lock():
    try:
        os.remove(_LOCK)
    except Exception:
        pass


def once():
    # v1.04：升级 worker 正在切目录时，禁止看门狗把旧 server 拉回来抢端口。
    # 标记放在安装目录的**父目录**，切换过程中任何一边都能看到。
    if os.path.exists(os.path.join(os.path.dirname(ROOT), ".agentdash-updating")):
        log.info("upgrade in progress -> watchdog paused")
        return "updating"
    ensure_usb_tether()          # 每次巡检按 apps.json 的 usb_tether 三态决定是否开 USB 共享
    tray_state = ensure_tray()   # v1.49：托盘是唯一没人监护的进程，先补上
    if tray_state not in ("alive", "cooldown"):
        log.info("tray state: %s", tray_state)
    split = is_split()           # v0.47：多个 server.py 并存 = 分裂态，必须清理
    if not split and is_healthy():
        log.debug("server healthy, nothing to do")
        return "ok"
    # v1.52：只有当**所有**候选端口都不可用时才退避 —— 那才是重启一万次也没用的死局。
    # 单是 8865 被保留段独占不算死局：server 会自己退到备选端口，手机靠发现跟随。
    if not split and port_reserved():
        log.error("NO USABLE PORT: base=%d alts=%s all unavailable "
                  "(reserved range or occupied). Restart skipped - run "
                  "tools/fix_port_reserve.bat as admin.",
                  portcfg.BASE, list(portcfg.ALT_PORTS))
        return "no-usable-port"
    log.warning("server UNHEALTHY (%s) -> restart",
                "split instances" if split else "not responding / not running")
    if not _acquire_lock():
        log.info("another watchdog instance is handling restart, skip")
        return "locked"
    try:
        kill_server()
        time.sleep(2)
        if is_healthy():
            return "recovered"  # 杀掉瞬间另一个实例已顶上
        free_port()            # 清掉抢占端口的 adb forward / 占坑进程
        time.sleep(1)
        # 再确认一遍：若并发的另一次 once() 已经先拉起了一个，就不再重复 launch
        if find_server_pids():
            log.info("server already relaunched by peer, skip duplicate launch")
            return "recovered"
        ok = launch_server()
        time.sleep(3)
        if is_healthy():
            log.info("server recovered after restart")
            return "restarted-ok" if ok else "recovered"
        log.error("server still down after restart attempt")
        return "failed"
    finally:
        _release_lock()


def loop(interval=15):
    log.info("watchdog loop start (interval=%ss)", interval)
    while True:
        try:
            once()
        except Exception as e:
            log.error("loop error: %r", e)
        time.sleep(interval)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AGENT 看板系统级看门狗")
    ap.add_argument("--once", action="store_true", help="单次检查+必要时重启（默认）")
    ap.add_argument("--loop", action="store_true", help="持续监控")
    ap.add_argument("--interval", type=int, default=15, help="--loop 模式下的检查间隔(秒)")
    args = ap.parse_args()
    if args.loop:
        loop(args.interval)
    else:
        print(once())
