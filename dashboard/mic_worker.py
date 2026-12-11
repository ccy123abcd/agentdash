"""麦克风独立进程入口。

看板进程（server.py）通过 mic_bridge.start() 把它拉起来，然后就不再管音频了：
音频回调、TCP 收包、抖动缓冲全在这个进程里，和看板的全量系统采集彻底隔离。

为什么必须拆：看板每 1.5 秒采集一次系统状态，其中 psutil.net_io_counters
在这台机器上要 2.3~5 秒，而且全程占着 GIL（实测后台线程停顿 1293ms）。
同进程时音频回调每几秒被冻一次，缓冲开多大都不够 —— 这就是"断断续续"的根。
"""

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# ---- 单实例保证 ----
# Windows 的 SO_REUSEADDR 允许两个进程同时 bind 端口，光靠端口判断挡不住重复实例。
# 两个实例会同时打开虚拟声卡，声音变成双份、缓冲互相打架。用命名互斥量最可靠。
# v0.48F：互斥量名带上端口。以前叫死的 "Global\AgentMicWorker"，同机装两个版本
# （自用版 8769 / 产品版 8869）时，先起的那个会把另一个永久挡在门外 ——
# 后起的 worker 一启动就 sys.exit(0)，表现成「桥在监听、麦克风进程就是不起来」。
os.environ["AGENTMIC_STANDALONE"] = "1"

import mic_bridge      # noqa: E402  （必须先设好环境变量再导入）

# v1.62：本进程独立于看板，server.py 的 bridge_auth.configure(TOKEN) 到不了这里。
# 不补这一步，token 为空 → 新 APK 的 AGENTAUTH 握手全部验不过 → 麦克风永远收不到。
import bridge_auth     # noqa: E402
bridge_auth.configure_from_env()

if os.name == "nt":
    import ctypes
    _k32 = ctypes.windll.kernel32
    _h = _k32.CreateMutexW(None, False, "Global\\AgentMicWorker-%d" % mic_bridge.PORT)
    if _k32.GetLastError() == 183:        # ERROR_ALREADY_EXISTS
        sys.exit(0)

if __name__ == "__main__":
    # ---- v0.28：Pro 门控在「独立音频进程启动之前」--------------------------
    # 看板那边 mic_bridge.start() 只是把这个进程拉起来；真正的声卡回调、
    # TCP 8869 收包、麦克风状态文件都在这里。所以门控必须落在本进程里，
    # 否则绕过看板直接跑 worker 就能白用 Pro。
    import license_core
    if not license_core.allowed("mic"):
        sys.exit(0)
    mic_bridge.start()
    while True:
        time.sleep(30)
        # 试用刚好在跑到一半到期时也要收口，不等用户重启电脑端。
        # allowed() 自带 10 秒缓存，30 秒巡检足够。
        if not license_core.allowed("mic"):
            sys.exit(0)
