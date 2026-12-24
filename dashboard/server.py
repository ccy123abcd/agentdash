"""AGENT 控制台 - 电脑信息采集、网页服务与应用启动

手机浏览器访问 http://<电脑IP>:8865/?k=<token>
"""
import ctypes
import ctypes.wintypes as wintypes
import gzip
import ipaddress                # v0.44：/api/pair 的局域网来源判定
import json
import os
import platform
import re
import secrets                 # v0.44：首次启动生成每机唯一 token
import socket
import subprocess
import sys
import threading
import time
import winreg
import faulthandler
faulthandler.enable()  # 崩溃/挂死时把栈打到 stderr，便于系统看门狗事后诊断
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote
from html import escape                     # v0.36：交接页回显的错误码要转义

import psutil

# 无论用什么方式启动（任务计划 / 双击 / 后台），都先把脚本所在目录
# 放进 import 路径，避免因为"当前工作目录不对"而找不到同目录的 icons_dyn
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 这个进程有 20 多个线程、CPU 60%+，默认 5ms 的 GIL 切换间隔会让麦克风的
# 收包线程和声卡回调排队等 GIL —— 表现出来就是"数据成串到达 + 输出断断续续"。
# 调短到 1ms，音频线程能更快拿到 GIL。默认 5ms 对音频来说太长了。
sys.setswitchinterval(0.001)

import adb_port               # v0.39：统一 adb 控制端口（import 时写 os.environ）
import icons_dyn
import cam_bridge
import mic_bridge
import netinfo
import hermes_l0           # v0.07：HERMES 只读适配器（事件 + 用量账本）
import claude_l0           # v0.15：Claude Code 只读适配器（事件）
import i18n                # v0.08：单一语言包（UI 文案 + TTS 固定短语）
import updater             # v1.04：更新引擎（检查 / 下载 / 校验 / 暂存）
import wake                # v1.05：手机省电待机后，电脑端按昨晚意图 adb 唤起重连
import license_core        # v0.28：S3 授权（Ed25519 验签 / 试用 / 换绑 / Pro 门控）
import homescreen_page     # v0.43：iPhone 主屏幕专用引导页（模块顶部导入，别写成局部 import）
import diagnostics         # v1.08：匿名诊断回传（opt-in，默认关，脱敏）
import pair_auth           # v1.61：配对窗口 + PC 确认 + 鉴权失败限速
import bridge_auth         # v1.61：cam/mic 桥 token 握手

try:
    from pycaw.pycaw import AudioUtilities
    import comtypes
    HAS_AUDIO = True
except Exception:
    HAS_AUDIO = False

try:
    sys.stdout.reconfigure(encoding="gbk", errors="replace", line_buffering=True)
except Exception:
    pass

# v1.52：端口交给 portcfg 解析。默认还是 8865；只有 8865 被 Windows 保留段独占
# （WinError 10013，Hyper-V/WSL 从动态端口段里切走）才会自动退到 ALT_PORTS 里
# 一个能绑的端口，并把结果写进 dashboard/.port，让 watchdog / tray 跟着认。
# 手机端不用改：UDP 发现回的是 AGENTDASH!ip:<实际端口>，手机自动跟随，不重装 APK。
import portcfg                                              # noqa: E402
PORT, PORT_SOURCE = portcfg.resolve()
if PORT is None:                     # 候选全被占：留着 8865 让下面的报错说人话
    PORT, PORT_SOURCE = portcfg.BASE, "none"
ROOT = os.path.dirname(os.path.abspath(__file__))

# v1.10：APK ↔ 电脑端协议版本。新 APK 在 UA 里带 AgentDashAndroid/<版本> proto/<N>；
# 老 APK（v1.09 及以前）没有这个 UA，按兼容放行，不会被误伤。
PROTOCOL_VERSION = 1
_UA_PROTO = re.compile(r"agentdashandroid/([0-9][0-9A-Za-z.\-]*)\s+proto/(\d+)", re.I)

# pythonw.exe 下 sys.stdout 是 None，print 会直接抛异常；这里兜底写到 run.log
if sys.stdout is None:
    sys.stdout = open(os.path.join(ROOT, "run.log"), "a", encoding="utf-8", buffering=1)
    sys.stderr = sys.stdout

# 所有路径都相对项目根推导，别写死盘符 —— 否则打包/换电脑/挪目录全散架
PROJ = os.path.dirname(ROOT)
ADB = os.path.join(PROJ, "platform-tools", "adb.exe")
LOG_DIR = os.path.join(PROJ, "logs")
CONFIG_PATH = os.path.join(ROOT, "apps.json")

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = json.load(f)
TOKEN = CONFIG.get("token", "")
APPS = CONFIG.get("apps", [])

# 状态页可选的模块（顺序即默认显示顺序）
# v0.22：新增 quad（四合一 2×2 复合卡），放在 disk 之后、procs 之前，
# 设置页 chip 顺序按这张表走；原来三张独立小卡 temp/phone/disk 仍在，可各自开关。
ALL_BLOCKS = ["mem", "net", "top", "cpu", "gpu", "temp", "phone", "disk", "quad", "procs", "log",
              "hw",     # v1.13：硬件详情（温度/风扇/刷新率/链路 ping/CPU 频率/电池）
              "quota"]  # v1.13：AI 额度面板（自己填 key 查余额，默认关）
# r0.54：出厂默认看板排版（对齐用户本机最美观的 8 块），ALL_BLOCKS 仍为设置页全量可选项。
DEFAULT_BLOCKS = ["mem", "net", "top", "cpu", "gpu", "quad", "procs", "log"]
# v0.20：状态页形态口径，存的是 [占几列, 占几行]，用户按「行×列」说。
# 只允许四种：1×1=[1,1]、1×2=[2,1]、2×2=[2,2]、2×6=[6,2]。
# 1×6 / 1×4 这类整行扁条一律不要：太扁，信息装不下。
# v0.22：VIBE 日志默认 2×2（配合四合一拼满 6×4），2×6 档位保留、可切回看完整事件行。
# 前端按屏幕宽度把列数降到 4 / 2 时会把跨度夹到列数以内，老手机也不会溢出。
_COMMON_SHAPES = [(1, 1), (2, 1), (2, 2)]
# v0.21：CPU/GPU 只有一个百分比，2×2 会变成大块空白，只给 1×1 / 1×2 两档。
_SIMPLE_SHAPES = [(1, 1), (2, 1)]
ALLOWED_BLOCK_SIZES = {
    "mem": _COMMON_SHAPES, "net": _COMMON_SHAPES,
    "cpu": _SIMPLE_SHAPES, "gpu": _SIMPLE_SHAPES,
    "temp": _COMMON_SHAPES, "phone": _COMMON_SHAPES,
    "disk": _COMMON_SHAPES,
    "quad": [(2, 2)],        # v0.22：四合一复合卡，四个小指标一格一个，只有 2×2
    "procs": [(2, 2)],       # 进程表 / 内存 TOP 信息量大：只有 2×2 方块一种形态
    "top": [(2, 2)],
    # v0.22：默认 2×2（配合四合一刚好把 6×4 拼满）；2×6 档位保留，用户可切回去
    "log": [(2, 2), (6, 2)],
    # v1.13：硬件详情信息量大（多项指标），只有 2×2 方块一种形态
    "hw": [(2, 2)],
    # v1.13：AI 额度两家两行，1×1 放不下，只给 2×2
    "quota": [(2, 2)],
}
DEFAULT_BLOCK_SIZES = {
    "mem": [2, 1], "net": [2, 1], "cpu": [2, 1], "gpu": [2, 1],
    "temp": [1, 1], "phone": [1, 1], "disk": [1, 1], "quad": [2, 2],
    "procs": [2, 2], "top": [2, 2], "log": [2, 2],
    "hw": [2, 2], "quota": [2, 2],
}


def _valid_size(k, v):
    """只认形态表里的 [列,行]；老配置残留的 1×6 / 1×4 之类直接判无效。"""
    if k not in ALL_BLOCKS or not isinstance(v, (list, tuple)) or len(v) != 2:
        return None
    try:
        pair = (max(1, min(6, int(v[0]))), max(1, min(3, int(v[1]))))
    except Exception:
        return None
    return pair if pair in ALLOWED_BLOCK_SIZES.get(k, ()) else None


def _block_sizes():
    """默认形态 + apps.json 里用户改过的合法形态，缺项/非法项自动补默认（老配置不用迁移）。"""
    out = {k: list(v) for k, v in DEFAULT_BLOCK_SIZES.items()}
    saved = CONFIG.get("block_sizes")
    if isinstance(saved, dict):
        for k, v in saved.items():
            pair = _valid_size(k, v)
            if pair:
                out[k] = list(pair)
    return out
# v1.34：默认文件夹改成按当前用户算（原来写死开发机的桌面路径，会随源码/分发包发出去）。
# 运行时优先用 apps.json 里记的 folder，这里只是全新安装时的兜底。
DEFAULT_FOLDER = os.path.join(os.path.expanduser("~"), "Desktop", "杂", "A")
CONFIG.setdefault("auto_update", False)   # v1.04：默认关，用户主动打开才自动下载
# v1.08：匿名诊断回传，默认关（opt-in）；端点默认指向平台，可被用户配置覆盖。
CONFIG.setdefault("diag_enabled", False)
CONFIG.setdefault("diag_endpoint", "https://aivaultpro.com/api/agentdash/diag")
# v1.12：手机网络共享三态（auto/always/never），默认 auto = 升级前的行为。
# 这里只负责规范化落盘并回给设置页；真正执行在独立进程 watchdog.ensure_usb_tether()。
CONFIG["usb_tether"] = (CONFIG.get("usb_tether")
                        if CONFIG.get("usb_tether") in ("auto", "always", "never")
                        else "auto")

FOLDER = CONFIG.get("folder") or DEFAULT_FOLDER
BLOCKS = [b for b in (CONFIG.get("blocks") or DEFAULT_BLOCKS) if b in ALL_BLOCKS]


def current_locale():
    """当前语言：apps.json 的 lang，缺省 zh。改成 en 即英文自用版。"""
    return i18n.normalize_locale(CONFIG.get("lang") or i18n.LOCALE)


def current_theme():
    """v0.25 当前主题：apps.json 的 theme，缺省 dark（已验收的 OLED 深色）。
    只认 dark / light 两个值，别的值一律回落深色，免得页面出现半套样式。"""
    return "light" if str(CONFIG.get("theme") or "dark").lower() == "light" else "dark"


def current_refresh():
    """v0.26 状态页主轮询间隔：apps.json 的 refresh_ms，缺省 3000。
    只认 1500 / 3000 / 5000，别的值一律回落 3000（跟前端 REFRESH_OPTIONS 一致）。"""
    try:
        v = int(CONFIG.get("refresh_ms", 3000))
    except (TypeError, ValueError):
        return 3000
    return v if v in (1500, 3000, 5000) else 3000


def _auto_update_loop():
    """v1.04：开关打开时每小时检查一次；有新版就后台下载，切换仍要用户确认。"""
    while True:
        try:
            if CONFIG.get("auto_update"):
                s = updater.check()
                if s.get("status") == "available" and not s.get("busy"):
                    updater.start_download()
        except Exception:
            pass
        time.sleep(3600)


threading.Thread(target=_auto_update_loop, name="auto-update", daemon=True).start()
diagnostics.start_watcher()   # v1.08：opt-in 后才抓日志错误摘要，默认关零开销
# v1.09：兑换码已兑哈希上报 + 吊销清单拉取，后台跑；激活本身永不联网等。
try:
    import voucher_core
    voucher_core.start_watcher()
except Exception:
    pass
# v1.13：更多硬件数据（温度/风扇/刷新率/链路 ping），后台 5s 刷缓存，不阻塞主循环
try:
    import hwdata
    hwdata.start_watcher()
except Exception:
    pass
# v1.13：额度面板（用户自填 API key，只存本机；5 分钟查一次，key 不下发前端）
try:
    import quota_core
    quota_core.start_watcher()
except Exception:
    pass


def start_install_worker():
    """v1.04：拉起独立 worker 做目录切换，server 自己不去替换自己。"""
    z = updater.staged()
    if not z:
        return False, "no_staged_package"
    m = updater.state().get("manifest") or {}
    ver = str(m.get("version") or "")
    if not ver:
        return False, "no_version"
    pyw = os.path.join(PROJ, "runtime", "python", "pythonw.exe")
    worker = os.path.join(ROOT, "updater_worker.py")
    if not (os.path.isfile(pyw) and os.path.isfile(worker)):
        return False, "missing_worker"
    args = '"%s" --root "%s" --zip "%s" --version "%s"' % (worker, PROJ, z, ver)
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "open", pyw, args, PROJ, 0)
        if int(rc) <= 32:
            return False, "shell_execute_failed_%s" % rc
    except Exception as e:
        return False, str(e)[:120]
    updater.mark_installing()
    return True, ""


def _L(zh, en):
    """服务端返回给前端看的短消息：按当前语言选。"""
    return en if current_locale() == "en" else zh


def save_config():
    """原子写入 apps.json，改坏了也不会留下半个文件"""
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(CONFIG, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# ---- v0.44：每机唯一 token + 局域网配对 ---------------------------------
# v0.34~v0.43 把同一枚固定 token 写进每个分发包的 apps.json，APK 也内置
# 同一枚，等于所有用户共用一把公开可查的钥匙。现在出厂配置 token 留空，
# PC 首次启动自己生成随机值写回 apps.json；自用版已有 token，原样不动。
# UDP 8866 发现协议保持原样（只回地址），旧 APK 的「广播找电脑」不会坏。
# v1.10：真实旧出厂 token 不再写进源码（红线：不许真实 token 进包）。
# 老于 v0.44 的固定 token 早已停用；这里只留占位值，升级到本版后
# 若 apps.json 里还是老值，ensure_token 会当成普通非空值保留——为彻底清掉，
# 分发包出厂配置本来就是空 token，首次启动必生成每机随机值。
LEGACY_FACTORY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN"


def stable_token_path():
    """客户把包装到只读目录（Program Files / 公司管控盘）时的落脚点。"""
    base = (os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
            or os.path.expanduser("~"))
    return os.path.join(base, "AgentDash", "token.json")


def _write_token(cfg, path, stable):
    """两处都尽力写：apps.json 写不进去时，至少用户目录里有一份稳定的。"""
    for p, payload in ((path, cfg), (stable, {"token": cfg.get("token", "")})):
        try:
            d = os.path.dirname(p)
            if d and not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, p)
        except Exception:
            pass


def ensure_token(cfg, path, is_dist=False, stable=None):
    """返回这台电脑最终使用的 token。可单测：传临时 path/stable 即可。

    三条客户场景都要照顾到：
      * 全新安装：apps.json 的 token 是空的 → 生成随机值；
      * 老客户升级：覆盖新版文件时保留了旧 apps.json，里面还是
        v0.34~v0.43 的出厂固定 token → 必须换掉，否则「升了等于没升」。
        用包根 VERSION 标记区分分发包；自用版没有这个标记，绝不动它；
      * 装到只读目录：apps.json 写不进去 → 落 %LOCALAPPDATA%，重启仍稳定。
    """
    stable = stable or stable_token_path()
    tok = (cfg.get("token") or "").strip()
    legacy = is_dist and tok == LEGACY_FACTORY_TOKEN
    if tok and not legacy:
        return tok

    def _valid(t):
        return bool(t) and t != LEGACY_FACTORY_TOKEN

    # 并发首启：别人可能已经写好了；只读目录：用户目录里可能已有稳定副本
    if not legacy:
        try:
            with open(path, "r", encoding="utf-8") as f:
                t = (json.load(f).get("token") or "").strip()
            if _valid(t):
                cfg["token"] = t
                return t
        except Exception:
            pass
    try:
        with open(stable, "r", encoding="utf-8") as f:
            t = (json.load(f).get("token") or "").strip()
        if _valid(t):
            cfg["token"] = t
            _write_token(cfg, path, stable)
            return t
    except Exception:
        pass

    # v1.61：token 从 16 位十六进制（64 bit）加长到 128 bit（32 位十六进制）。
    # 只影响「新生成」的 token；老客户 apps.json 里已有的 token 原样保留，
    # 避免升级后把已配对手机锁在门外（取舍见 CHANGELOG v1.61）。
    cfg["token"] = secrets.token_hex(16)    # v1.61：128 bit
    _write_token(cfg, path, stable)
    return cfg["token"]


# 分发包根目录有 VERSION，自用版没有 —— 用它区分「要不要迁移旧 token」，
# 零新增标记文件，也不会误动自用版现有的固定 token。
TOKEN = ensure_token(CONFIG, CONFIG_PATH,
                     is_dist=os.path.isfile(os.path.join(PROJ, "VERSION")))

# v1.61：把本机 token 注入桥握手模块（桥与 server 同进程，共享这一份）。
bridge_auth.configure(TOKEN)
# v1.62：麦克风桥跑在**独立进程**（mic_worker.py）里，同进程注入到不了那边。
# 写进环境变量，mic_bridge 拉起 worker 时 env=dict(os.environ) 会带过去，
# worker 里 bridge_auth.configure_from_env() 取用。否则 worker 的 token 为空，
# 新 APK 的 AGENTAUTH 握手一律验不过 → 手机在推、电脑收不到。
os.environ["AGENTDASH_TOKEN"] = TOKEN

# ---- v1.61：配对确认（PC 弹窗）---------------------------------------------
# 服务进程弹 MessageBox 需要用户在本机点一下；用户同意的请求由 pair_auth 记成
# 「已批准、待消费」的一条（带来源 IP + 过期时间），手机下一次轮询才取走 token。
# v1.63：原来这里另有一个 _PAIR_APPROVED 集合，点同意时既写集合又消费掉 pending，
# 轮询再 confirm 必然落空 → 永远 403 pair_pending（Morty 实测复现）。
# 现在批准状态统一由 pair_auth 管，本文件不再保存任何批准集合。
def _pair_prompt(nonce, ip):
    """弹 PC 确认框：显示请求设备 IP，用户同意才把该请求标记为已批准。"""
    try:
        s = i18n.ui_strings(current_locale())
        title = s.get("pair_prompt") or "AgentDash"
        text = (s.get("pair_ask") or
                "设备 IP：{ip}\n\n这是你的新设备吗？点『是』才发凭证。").format(ip=ip)
        # MB_YESNO(0x4) | MB_ICONQUESTION(0x20) | MB_TOPMOST(0x40000)
        ret = ctypes.windll.user32.MessageBoxW(None, text, title, 0x40024)
        pair_auth.confirm(nonce, ret == 6)   # IDYES=6；同意→转「待消费」，拒绝→丢弃
    except Exception:
        pair_auth.confirm(nonce, False)      # 弹窗失败 = 拒绝（fail-closed）


def is_lan_ip(s):
    """v0.44：/api/pair 与 /setup 的连接卡片，只拒绝「明确是公网」的来源。

    客户网络千奇百怪：公司网段、VPN、Tailscale(100.64/10)、link-local、
    虚拟网卡、IPv6 ULA……列白名单一定漏。实测这些地址的 is_global 全是
    False，只有真正的公网地址（公共 DNS 之类）是 True，所以反过来判更兼容；
    8865 本来就是只该在局域网暴露的端口，不新增任何端口。
    """
    try:
        return not ipaddress.ip_address(s or "").is_global
    except Exception:
        return False


STATE = {}
PHONE = {"online": False}
LOCK = threading.Lock()
PREV_NET = {}
PREV_NET_TS = [time.time()]
# v0.27：collect_net 降频缓存。这台机器有 25 个网卡（Hyper-V/WSL 虚拟网卡），
# psutil.net_io_counters(pernic=True) 一次要 1.5~2.5s，不能每轮都付这个代价。
_NET_NEXT_TS = [0.0]
_NET_CACHE = []

# ---- v0.27：CPU 独立采样 ----------------------------------------------------
# 原来 CPU 跟一堆慢采集挤在同一个 loop_collect 里：整轮 3~5s + sleep(1.5)，
# 非阻塞采样拿到的是「跨整个周期的平均值」，STATE 又要整轮结束才更新，
# 手机上那个数最坏滞后 10s+，跟任务管理器对不上。
# 现在单独一个线程每 1 秒取一次准窗口，/api/stats 返回前现读。
# 关键：loop_collect 里不再调用非阻塞版 —— 它共用模块级时间戳，
# 两个线程同时调会互相把 delta 偷走，数值会乱跳。
CPU_LIVE = {"pct": 0.0, "cores": [], "freq": 0}
CPU_LOCK = threading.Lock()


def _split_pdh_csv(line):
    s = line.strip()
    if s.startswith('"'):
        s = s[1:]
    if s.endswith('"'):
        s = s[:-1]
    return s.split('","')


def _cpu_pdh_one(proc):
    """从常驻 typeperf 子进程读一行，解析成 (overall, cores)。失败抛异常。"""
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("typeperf stdout closed")
    line = line.strip()
    if line.startswith('"(PDH-CSV'):
        return None  # 表头
    if '"' not in line:
        return None
    parts = _split_pdh_csv(line)
    if len(parts) < 3:
        return None
    vals = []
    for p in parts[1:]:  # 跳过时间戳
        try:
            vals.append(float(p))
        except Exception:
            return None
    # 末列 = (_Total) 整体；倒数第二列 = NUMA 节点合计 (0,_Total)；其余为每核
    return vals[-1], [round(v) for v in vals[:-2]]


def _loop_cpu_pdh():
    """Windows：直接读 PDH 的「% Processor Utility」计数器。
    这个数 = 任务管理器「CPU 利用率」用的口径（按当前频率相对最高频率归一化），
    psutil 的 cpu_percent 报的是「忙时占比 % Processor Time」，跟任务管理器对不上。
    用 typeperf 起一个常驻子进程，每秒一行：整体 + 每核 Utility。"""
    # typeperf 优先走 System32 绝对路径（用户机器 PATH 可能不全），找不到再用裸名
    tp = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      "System32", "typeperf.exe")
    if not os.path.exists(tp):
        tp = "typeperf"
    cmd = [tp, "-si", "1",
           r"\Processor Information(*)\% Processor Utility"]
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1, creationflags=flags)
    seen_hdr = False
    while True:
        try:
            r = _cpu_pdh_one(proc)
        except Exception:
            # 子进程挂了 / 计数器本地化名取不到，交给外层退回到 psutil
            try:
                proc.wait(timeout=1)
            except Exception:
                pass
            raise
        if r is None:
            seen_hdr = True
            continue
        if not seen_hdr:
            continue
        overall, cores = r
        f = psutil.cpu_freq()
        with CPU_LOCK:
            CPU_LIVE["pct"] = round(overall, 1)
            CPU_LIVE["cores"] = cores
            CPU_LIVE["freq"] = round(f.current) if f else 0
            CPU_LIVE["src"] = "pdh"


def _loop_cpu_psutil():
    psutil.cpu_percent(percpu=True, interval=None)   # 预热基准
    while True:
        try:
            # 一次调用同时拿每核和整体：整体利用率 = 各逻辑核百分比的平均
            cs = psutil.cpu_percent(percpu=True, interval=1) or []
            pct = sum(cs) / len(cs) if cs else 0.0
            f = psutil.cpu_freq()
            with CPU_LOCK:
                CPU_LIVE["pct"] = round(pct, 1)
                CPU_LIVE["cores"] = [round(c) for c in cs]
                CPU_LIVE["freq"] = round(f.current) if f else 0
                CPU_LIVE["src"] = "psutil"
        except Exception:
            time.sleep(1)


def loop_cpu():
    # Windows 优先用 PDH Utility（对齐任务管理器）；失败再退回 psutil 忙时占比
    if os.name == "nt":
        try:
            _loop_cpu_pdh()
        except Exception:
            pass
    _loop_cpu_psutil()


def cpu_snapshot():
    # v0.39：PDH 的 % Processor Utility 按标称频率归一化，睿频时能超过 100%
    # （微软 KB3200459，任务管理器同口径）——采集没错，是显示不该印 121%。
    # 看板数字夹到 0~100，原始值另给 pct_raw 供诊断；采集口径与 CPU_LIVE 不动。
    with CPU_LOCK:
        d = dict(CPU_LIVE)
    raw = d.get("pct", 0.0) or 0.0
    d["pct_raw"] = round(raw, 1)
    d["pct"] = round(max(0.0, min(100.0, raw)), 1)
    return d
SYSINFO = {}
LOG_RE = re.compile(r"^\[?(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]?\s*(.*)$")

# ---- v0.06：AI Agent 事件流（自用版最小验证）--------------------------------
# 以后外部 N 个 Agent 适配器都写这一份 jsonl；手机端只认这里的统一结构。
# 不把对话正文写进来，只存「来源 / 类型 / 一句话摘要」。
EVENTS_PATH = os.path.join(LOG_DIR, "events.jsonl")
os.makedirs(LOG_DIR, exist_ok=True)
EVENTS_LOCK = threading.Lock()
SPEAKABLE_KINDS = {"done", "error", "fallback", "approval", "need_input"}


def _events_last_id():
    """用毫秒时间戳做单调 id：事件文件被清掉、服务重启也不会让客户端游标倒退。"""
    last = 0
    try:
        with open(EVENTS_PATH, "r", encoding="utf-8") as f:
            for ln in f:
                try:
                    last = max(last, int(json.loads(ln).get("id", 0)))
                except Exception:
                    continue
    except Exception:
        pass
    return max(last, int(time.time() * 1000))


EVENTS_LAST_ID = _events_last_id()


def append_event(body):
    global EVENTS_LAST_ID
    source = str(body.get("source") or "AGENT").strip()[:24]
    kind = str(body.get("kind") or "info").strip().lower()[:24]
    text = str(body.get("text") or "").strip()[:160]
    if not text:
        return None
    speakable = kind in SPEAKABLE_KINDS
    ev = {"id": 0, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
          "source": source, "kind": kind, "text": text,
          "speak": speakable,
          # v0.08：播报文本与显示文本解耦——只念按 kind 映射的固定短句，
          # 绝不念 text（英文标题 / hex 串会被逐字母念，很难受）。text 仍给卡片显示。
          "speak_text": i18n.speak_for(kind, current_locale()) if speakable else ""}
    with EVENTS_LOCK:
        EVENTS_LAST_ID = max(EVENTS_LAST_ID + 1, int(time.time() * 1000))
        ev["id"] = EVENTS_LAST_ID
        with open(EVENTS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        # 只留最近 500 行，避免长期跑把文件撑大
        try:
            if os.path.getsize(EVENTS_PATH) > 512 * 1024:
                with open(EVENTS_PATH, "r", encoding="utf-8") as f:
                    keep = f.readlines()[-500:]
                with open(EVENTS_PATH, "w", encoding="utf-8") as f:
                    f.writelines(keep)
        except Exception:
            pass
    return ev


def read_events(after, limit=50):
    with EVENTS_LOCK:
        if not os.path.exists(EVENTS_PATH):
            return []
        try:
            size = os.path.getsize(EVENTS_PATH)
            with open(EVENTS_PATH, "rb") as f:
                if size > 65536:
                    f.seek(size - 65536)
                    f.readline()
                lines = f.readlines()[-limit:]
        except Exception:
            return []
    out = []
    for raw in lines:
        try:
            e = json.loads(raw.decode("utf-8", "ignore"))
            if int(e.get("id", 0)) > after:
                out.append(e)
        except Exception:
            continue
    return out

# 进程 CPU / 磁盘IO 采样缓存（跨周期算占用率、读写速率）
_PROC_CPU = {}
_PROC_IO = {}
_NCPU = psutil.cpu_count(logical=True) or 1
_SKIP_PROCS = {"system idle process", "idle"}


# ---------------------------------------------------------------- 基础工具
def sh(args, timeout=6):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           creationflags=0x08000000, errors="replace")
        return (p.stdout or "").strip()
    except Exception:
        return ""


def reg(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            v = winreg.QueryValueEx(k, name)[0]
            return str(v).strip() if v is not None else None
    except Exception:
        return None


def fmt_uptime(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, _ = divmod(sec, 60)
    if current_locale() == "en":
        if d:
            return f"{d}d {h}h"
        if h:
            return f"{h}h {m}m"
        return f"{m}m"
    if d:
        return f"{d}天{h}小时"
    if h:
        return f"{h}小时{m}分"
    return f"{m}分"


# ---------------------------------------------------------------- 静态信息
def collect_sysinfo():
    cpu_name = reg(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString") or ""
    board_path = r"HARDWARE\DESCRIPTION\System\BIOS"
    mem_total = round(psutil.virtual_memory().total / 1073741824, 1)
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except Exception:
            continue
        disks.append({"mnt": part.device.rstrip("\\"), "total": round(u.total / 1073741824, 1)})
    disks = disks[:4]

    gpu = {"name": "", "driver": ""}
    out = sh(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"])
    if out:
        p = [x.strip() for x in out.split(",")]
        gpu["name"] = p[0]
        gpu["driver"] = p[1] if len(p) > 1 else ""

    try:
        u32 = ctypes.windll.user32
        u32.SetProcessDPIAware()
        screen = f"{u32.GetSystemMetrics(0)}x{u32.GetSystemMetrics(1)}"
    except Exception:
        screen = ""

    res = {
        "cpu": cpu_name.replace("(R)", "").replace("(TM)", "").replace("CPU", "").replace("  ", " ").strip(),
        "cores": psutil.cpu_count(logical=False),
        "threads": psutil.cpu_count(logical=True),
        "freq_max": round((psutil.cpu_freq().max or 0) / 1000, 2) if psutil.cpu_freq() else 0,
        "board": f"{reg(board_path,'BaseBoardManufacturer') or ''} {reg(board_path,'BaseBoardProduct') or ''}".strip(),
        "model": f"{reg(board_path,'SystemManufacturer') or ''} {reg(board_path,'SystemProductName') or ''}".strip(),
        "bios": f"{reg(board_path,'BIOSVendor') or ''} {reg(board_path,'BIOSVersion') or ''}".strip(),
        "bios_date": (reg(board_path, "BIOSReleaseDate") or "")[:10],
        "mem_total": mem_total,
        "disks": disks,
        "gpu": gpu,
        "os": f"{platform.system()} {platform.release()}",
        "os_ver": platform.version(),
        "host": socket.gethostname(),
        "screen": screen,
        "arch": platform.machine(),
    }
    return res


# ---------------------------------------------------------------- 动态采集
def collect_gpu():
    out = sh(["nvidia-smi",
              "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
              "--format=csv,noheader,nounits"])
    if not out:
        return None
    p = [x.strip() for x in out.split(",")]

    def num(v):
        try:
            return round(float(v), 1)
        except Exception:
            return None

    return {"temp": num(p[0]), "util": num(p[1]), "mem_used": num(p[2]),
            "mem_total": num(p[3]), "power": num(p[4]) if len(p) > 4 else None}


def collect_net(force=False):
    """v0.27：每 6 秒才真正查一次网卡计数器。
    psutil.net_io_counters(pernic=True) 在这台机器上要 1.5~2.5s（25 个网卡），
    原来它把整个 loop_collect 拖成 4.6~6.5s 一轮。跳过的轮次直接复用上次结果；
    PREV_NET / PREV_NET_TS 只在真采集时更新，dt 会自动变长，速率口径不变。"""
    now = time.time()
    if not force and now < _NET_NEXT_TS[0]:
        return list(_NET_CACHE)
    cur = psutil.net_io_counters(pernic=True)
    dt = max(now - PREV_NET_TS[0], 0.1)
    ifaces = []
    for name, c in cur.items():
        low = name.lower()
        if low.startswith("loopback"):
            continue
        if c.bytes_sent + c.bytes_recv < 1048576:
            continue
        prev = PREV_NET.get(name)
        PREV_NET[name] = c
        if prev is None:
            continue
        up = max((c.bytes_sent - prev.bytes_sent) / dt / 1048576, 0)
        down = max((c.bytes_recv - prev.bytes_recv) / dt / 1048576, 0)
        ifaces.append({"name": name, "up": round(up, 2), "down": round(down, 2)})
    PREV_NET_TS[0] = now
    ifaces.sort(key=lambda x: x["up"] + x["down"], reverse=True)
    _NET_CACHE[:] = ifaces[:3]
    _NET_NEXT_TS[0] = now + 6.0
    return list(_NET_CACHE)


def collect_top_procs(n=5, plist=None):
    """按内存占用聚合同名进程，取前 n 名"""
    agg = {}
    disp = {}
    for p in (plist if plist is not None else psutil.process_iter(["name", "memory_info"])):
        try:
            nm = (p.info.get("name") or "").strip()
            if not nm:
                continue
            rss = p.info["memory_info"].rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        key = nm.lower()
        agg[key] = agg.get(key, 0) + rss
        disp.setdefault(key, nm)
    items = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:n]
    top = items[0][1] if items else 1
    out = []
    for key, rss in items:
        name = disp[key]
        if name.lower().endswith(".exe"):
            name = name[:-4]
        out.append({"name": name, "mem": round(rss / 1048576, 1),
                    "share": round(rss / top * 100, 1) if top else 0})
    return out


def collect_procs(plist=None):
    """白名单里本地程序的运行状态（网页类不参与）"""
    running = {}
    for p in (plist if plist is not None else psutil.process_iter(["name", "memory_info"])):
        try:
            nm = (p.info.get("name") or "").lower()
            if nm in running:
                continue
            mem = 0.0
            try:
                mem = round(p.info["memory_info"].rss / 1048576, 1)
            except Exception:
                pass
            running[nm] = mem
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    out = []
    for a in APPS:
        if a["type"] != "exe":
            continue
        key = (a.get("proc") or "").lower()
        mem = running.get(key)
        out.append({"name": a["name"], "running": mem is not None,
                    "mem": mem or 0})
    return out[:5]


def collect_proc_top5(n=5, plist=None):
    """按 CPU 占用取前 n 个进程，附带 CPU% / 内存 / 磁盘读写速率。
    网络按进程无法可靠获取，省略。CPU 占用率需要跨周期算 delta，
    所以这里自己缓存上次采样，而不是依赖 process_iter 的瞬时值。"""
    now = time.time()
    rows = []
    for p in (plist if plist is not None else psutil.process_iter(["pid", "name", "memory_info"])):
        try:
            pid = p.info["pid"]
            nm = (p.info.get("name") or "").strip()
            if not nm or pid == 0 or nm.lower() in _SKIP_PROCS:
                continue
            rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
            # CPU：取累计 user+system 时间，与上一次采样算 delta
            try:
                ct = p.cpu_times()
                cur = ct.user + ct.system
            except Exception:
                cur = 0
            prev = _PROC_CPU.get(pid)
            _PROC_CPU[pid] = (cur, now)
            cpu = 0.0
            if prev:
                dt = now - prev[1]
                if dt > 0:
                    # 除以逻辑核心数，得到"占整机 CPU 的百分比"（和任务管理器一致）
                    cpu = (cur - prev[0]) / dt * 100.0 / _NCPU
            # 磁盘 IO：累计读写字节，算速率（对所有进程都记一次，保证预热）
            try:
                io = p.io_counters()
                rb, wb = io.read_bytes, io.write_bytes
            except Exception:
                rb, wb = 0, 0
            pio = _PROC_IO.get(pid)
            dr = dw = 0.0
            if pio:
                dt = max(now - pio[2], 0.1)
                dr = max((rb - pio[0]) / dt / 1024, 0)   # KB/s
                dw = max((wb - pio[1]) / dt / 1024, 0)
            _PROC_IO[pid] = (rb, wb, now)
            rows.append((nm, cpu, rss, dr, dw))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    rows.sort(key=lambda r: r[1], reverse=True)
    out = []
    for nm, cpu, rss, dr, dw in rows[:n]:
        name = nm[:-4] if nm.lower().endswith(".exe") else nm
        out.append({"name": name, "cpu": round(cpu, 1),
                    "mem": round(rss / 1048576, 1),
                    "disk_r": round(dr, 1), "disk_w": round(dw, 1)})
    # 缓存别无限涨
    if len(_PROC_CPU) > 600:
        _PROC_CPU.clear()
    if len(_PROC_IO) > 600:
        _PROC_IO.clear()
    return out


def collect_phone():
    out = sh([ADB, "shell", "dumpsys battery"], timeout=12)
    if not out or "level" not in out:
        return {"online": False}
    d = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            d[k.strip().lower()] = v.strip()
    if current_locale() == "en":
        status_map = {"1": "Unknown", "2": "Charging", "3": "Discharging",
                      "4": "Not charging", "5": "Full"}
        unknown = "Unknown"
    else:
        status_map = {"1": "未知", "2": "充电中", "3": "放电中", "4": "未充电", "5": "已充满"}
        unknown = "未知"
    try:
        temp = round(int(d.get("temperature", "")) / 10, 1)
    except Exception:
        temp = None
    return {"online": True, "level": int(d.get("level", 0) or 0),
            "status": status_map.get(d.get("status", ""), unknown), "temp": temp}


# v0.13：collect_logs() 已删除。它读的 net_daemon.log / net_watchdog.log 从不存在，
# 日志页恒空；状态页日志卡与「实时日志」页都改成 VIBE CODING 事件流。


def app_target_exists(a):
    """按钮指向的目标还在不在。url 由浏览器负责解析，恒为真；
    文件类目标（.lnk / .exe）被卸载、搬走、换盘后，手机端按钮就能常驻
    置灰写明原因，而不是等用户点一下才报「快捷方式不存在」。"""
    if a.get("type") == "url":
        return True
    t = (a.get("target") or "").replace("/", "\\")
    return bool(t) and os.path.exists(t)


def apps_state():
    running = set()
    for p in psutil.process_iter(["name"]):
        try:
            running.add((p.info.get("name") or "").lower())
        except Exception:
            continue
    res = []
    for a in APPS:
        item = {"id": a["id"], "name": a["name"], "type": a["type"],
                "icon": a.get("icon", ""), "host": "", "icon_url": "",
                "exists": app_target_exists(a)}
        if a["type"] == "exe":
            item["running"] = (a.get("proc", "").lower() in running)
        else:
            item["running"] = False
            if a["type"] == "url":
                item["host"] = urlparse(a["target"]).netloc.replace("www.", "")
        # 静态图标优先，没有就让服务端现场抠
        if a.get("icon"):
            item["icon_url"] = "/icons/" + a["icon"]
        elif os.path.isfile(a.get("target", "")):
            item["icon_url"] = "/api/icon?p=" + quote(a["target"]) + "&k=" + TOKEN
        res.append(item)
    return res


# ---------------------------------------------------------------- 音频
VK_MEDIA = {"play": 0xB3, "next": 0xB0, "prev": 0xB1}
AUDIO_LOCK = threading.Lock()   # 写音量串行化，避免多个 HTTP 线程抢着写同一个端点


def audio_endpoint():
    """现取默认播放设备的音量接口（**不能缓存**）。

    pycaw 返回的 COM 接口是线程绑定的：在一个线程里建、拿到 HTTP 线程里用，
    会出现"返回成功但其实没写进去"，或者读到另一个设备的假值。
    症状就是手机上拖音量条、电脑毫无反应，过一会儿又跳回旧值。
    每次现取只要几毫秒，1.5 秒采一次完全够。
    """
    if not HAS_AUDIO:
        return None
    try:
        comtypes.CoInitialize()      # 每个线程第一次用 COM 都要初始化
    except Exception:
        pass                         # 已经初始化过会报错，忽略
    try:
        return AudioUtilities.GetSpeakers().EndpointVolume
    except Exception:
        return None


def collect_audio():
    ep = audio_endpoint()
    if ep is None:
        return {"ok": False, "vol": 0, "mute": False}
    try:
        return {"ok": True,
                "vol": round(ep.GetMasterVolumeLevelScalar() * 100),
                "mute": bool(ep.GetMute())}
    except Exception:
        return {"ok": False, "vol": 0, "mute": False}


def media_key(vk):
    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)   # KEYEVENTF_KEYUP


def do_media(action, value):
    if action in VK_MEDIA:
        media_key(VK_MEDIA[action])
        return True, "ok"
    with AUDIO_LOCK:
        ep = audio_endpoint()
        if ep is None:
            return False, "音频设备不可用"
        if action == "mute":
            ep.SetMute(0 if ep.GetMute() else 1, None)
            return True, "ok"
        if action == "vol":
            v = max(0, min(100, int(value or 0)))
            ep.SetMasterVolumeLevelScalar(v / 100.0, None)
            return True, "ok"
    return False, "unknown action"


def phone_loop():
    while True:
        try:
            PHONE.clear()
            PHONE.update(collect_phone())
        except Exception:
            PHONE.clear()
            PHONE.update({"online": False})
        time.sleep(5)


def loop_collect():
    if HAS_AUDIO:
        try:
            comtypes.CoInitialize()   # 后台线程用 COM 必须先初始化
        except Exception:
            pass
    # v0.27：CPU 采样整体搬到 loop_cpu，这里一次非阻塞采样都不调，
    # 避免和独立线程抢同一个模块级时间戳。
    collect_net(force=True)
    while True:
        try:
            # v0.27：三个进程模块共用一次进程枚举，原来各遍历一遍全部进程
            plist = list(psutil.process_iter(["pid", "name", "memory_info"]))
            mem = psutil.virtual_memory()
            disks = []
            for part in psutil.disk_partitions(all=False):
                if "cdrom" in part.opts or not part.fstype:
                    continue
                try:
                    u = psutil.disk_usage(part.mountpoint)
                except Exception:
                    continue
                disks.append({"mnt": part.device.rstrip("\\"), "pct": round(u.percent, 1),
                              "free": round(u.free / 1073741824, 1),
                              "total": round(u.total / 1073741824, 1)})
            data = {
                "ts": int(time.time()),
                "uptime": fmt_uptime(time.time() - psutil.boot_time()),
                "cpu": cpu_snapshot(),
                "mem": {"used": round(mem.used / 1073741824, 1),
                        "total": round(mem.total / 1073741824, 1),
                        "pct": round(mem.percent, 1)},
                "gpu": collect_gpu(),
                "disk": disks[:3],
                "net": collect_net(),
                "procs": collect_procs(plist),
                "top": collect_top_procs(5, plist),
                "proc_top5": collect_proc_top5(5, plist),
                "audio": collect_audio(),
                "phone": dict(PHONE),
                "apps": apps_state(),
            }
            with LOCK:
                STATE.clear()
                STATE.update(data)
        except Exception as e:
            with LOCK:
                STATE["error"] = str(e)
        time.sleep(1.5)


# ---------------------------------------------------------------- 启动应用
def activate_window(pid):
    user32 = ctypes.windll.user32
    found = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(CB(cb), 0)
    if not found:
        return False
    hwnd = found[0]
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    return True


def launch(app):
    target = app["target"]
    if app["type"] == "url":
        os.startfile(target)
        return True, "已在浏览器打开"

    if app["type"] == "lnk":
        if not os.path.exists(target):
            return False, "快捷方式不存在"
        os.startfile(target)   # 由系统解析，Brave PWA / steam:// 都能处理
        return True, "已启动"

    proc_name = app.get("proc", "").lower()
    if proc_name:
        for p in psutil.process_iter(["pid", "name"]):
            try:
                if (p.info.get("name") or "").lower() == proc_name:
                    if activate_window(p.info["pid"]):
                        return True, "已切换到前台"
                    return True, "已在运行"
            except Exception:
                continue

    if not os.path.exists(target):
        return False, "文件不存在"
    os.startfile(target)
    return True, "已启动"


# ---------------------------------------------------------------- 配置读写
def _inside(path, root):
    """path 必须在 root 里，防止拿文件夹接口到处翻盘"""
    try:
        p = os.path.abspath(path).lower().rstrip("\\")
        r = os.path.abspath(root).lower().rstrip("\\")
        return p == r or p.startswith(r + "\\")
    except Exception:
        return False


def _norm_app(a, idx):
    typ = (a.get("type") or "").strip()
    target = (a.get("target") or "").replace("\\", "/").strip()
    if typ not in ("exe", "lnk", "url"):
        raise ValueError("类型不对")
    if typ in ("exe", "lnk") and not os.path.isfile(target.replace("/", "\\")):
        raise ValueError("文件不存在：" + target)
    base = os.path.splitext(os.path.basename(target))[0]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    name = (a.get("name") or base or "应用").strip()[:20]
    aid = (a.get("id") or "").strip()
    if not aid:
        aid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or f"app{idx}"
    item = {"id": aid, "name": name, "type": typ, "target": target}
    if a.get("icon"):
        item["icon"] = a["icon"]
    if typ == "exe" and a.get("proc"):
        item["proc"] = a["proc"]
    return item


def _refresh_quota_async():
    """v1.15：后台重查 AI 额度，不阻塞保存响应。

    为什么要它：quota_core 有 5 分钟缓存，用户在 /keys 填完 key 要干等 5 分钟
    才看到余额；清空 key 后旧余额还会挂 5 分钟（既不准也难看）。改 key 即触发重查。
    失败一律吞掉 —— 额度是锦上添花，绝不能影响配置保存。
    """
    try:
        import quota_core
        threading.Thread(target=quota_core.refresh, daemon=True).start()
    except Exception:
        pass


def apply_config(body):
    global FOLDER, BLOCKS, APPS
    keys_changed = False          # v1.15：key 改过就作废额度缓存
    try:
        if "blocks" in body:
            bl = [b for b in body["blocks"] if b in ALL_BLOCKS]
            if not bl:
                return False, "至少要留一个模块"
            CONFIG["blocks"] = bl
            BLOCKS = bl
        if "folder" in body:
            f = (body["folder"] or "").replace("/", "\\").strip()
            if f and not os.path.isdir(f):
                return False, "文件夹不存在"
            if f:
                CONFIG["folder"] = f
                FOLDER = f
        if "apps" in body:
            apps = []
            seen = set()
            for i, a in enumerate(body["apps"]):
                item = _norm_app(a, i)
                while item["id"] in seen:
                    item["id"] += "-2"
                seen.add(item["id"])
                apps.append(item)
            CONFIG["apps"] = apps
            APPS = apps
        # 手机端偏好：设置页的两个开关。写进 apps.json，
        # mic_bridge 的独立进程每 5 秒读一次，关掉后不再用 adb 拉起 MicService。
        if "haptic" in body:
            CONFIG["haptic"] = bool(body["haptic"])
        if "mic_auto" in body:
            CONFIG["mic_auto"] = bool(body["mic_auto"])
        # v1.46：屏幕常亮开关。存这里是为了换手机/重装后仍保留；
        # 真正的 flag 由 APK 原生层按这个值加/清 FLAG_KEEP_SCREEN_ON。
        if "keep_screen" in body:
            CONFIG["keep_screen"] = bool(body["keep_screen"])
        # v1.04：自动更新开关，默认关；打开后只自动下载，切换仍要确认
        if "auto_update" in body:
            CONFIG["auto_update"] = bool(body["auto_update"])
        # v1.08：匿名诊断回传，opt-in 默认关；端点只接受 https，防被改成本地明文外发
        if "diag_enabled" in body:
            CONFIG["diag_enabled"] = bool(body["diag_enabled"])
        # v1.13：用户自填的 AI API key（只存本机运行态 apps.json，绝不进包/APK/前端回包）
        if "api_keys" in body and isinstance(body["api_keys"], dict):
            ks = CONFIG.get("api_keys") or {}
            for prov in ("deepseek", "openrouter"):
                if prov in body["api_keys"]:
                    v = str(body["api_keys"][prov] or "").strip()[:200]
                    if v:
                        ks[prov] = v
                    else:
                        ks.pop(prov, None)   # 传空 = 清除
            CONFIG["api_keys"] = ks
            keys_changed = True
        # v1.12：手机网络共享三态，只收 auto/always/never，坏值回落 auto（不改旧行为）
        if "usb_tether" in body:
            CONFIG["usb_tether"] = (body["usb_tether"]
                                    if body["usb_tether"] in ("auto", "always", "never")
                                    else "auto")
        if "diag_endpoint" in body:
            ep = str(body["diag_endpoint"] or "").strip()
            if ep.startswith("https://"):
                CONFIG["diag_endpoint"] = ep[:300]
        # 语言：zh / en，切英文自用版只改这一项，页面重载即生效
        if "lang" in body:
            CONFIG["lang"] = i18n.normalize_locale(body["lang"])
        # v1.38：手机端字号档位。只收三档，缺省 normal（老用户行为不变）
        if "font_scale" in body:
            fs = str(body.get("font_scale") or "normal").strip().lower()
            CONFIG["font_scale"] = fs if fs in ("small", "normal", "large") else "normal"
        # v0.25：黑 / 白主题，只收 dark / light，缺省深色（原 OLED 版）
        if "theme" in body:
            CONFIG["theme"] = "light" if str(body["theme"]).lower() == "light" else "dark"
        # v0.26：状态页刷新频率，只收 1500 / 3000 / 5000，别的值回落 3000
        if "refresh_ms" in body:
            try:
                rv = int(body["refresh_ms"])
            except (TypeError, ValueError):
                rv = 3000
            CONFIG["refresh_ms"] = rv if rv in (1500, 3000, 5000) else 3000
        # v0.20：状态页每块占几列几行（[列, 行]），只收形态表里的合法值。
        # 前端会回传整份 block_sizes，顺手把老配置里被禁用的扁条清掉。
        if "block_sizes" in body and isinstance(body["block_sizes"], dict):
            sizes = {}
            for k, v in body["block_sizes"].items():
                pair = _valid_size(k, v)
                if pair:
                    sizes[k] = list(pair)
            if sizes:
                CONFIG["block_sizes"] = sizes
        save_config()
        # v1.15：key 一改就让额度缓存立刻作废并后台重查。
        # 必须放在 save_config() 之后 —— quota_core.refresh() 读的是磁盘文件，
        # 提前跑会读到还没写入的旧配置。异步跑，不阻塞保存响应。
        # 清空 key 时尤其要快：不能还挂着 5 分钟前的旧余额。
        if keys_changed:
            _refresh_quota_async()
        return True, _L("已保存", "Saved")
    except ValueError as e:
        return False, str(e)
    except Exception as e:
        return False, f"保存失败: {e}"


# ---------------------------------------------------------------- HTTP
def safe_path(url_path):
    p = url_path.split("?")[0]
    if p in ("/", "/index.html"):
        return os.path.join(ROOT, "index.html")
    if p.startswith("/icons/"):
        name = os.path.basename(p)
        if name.endswith(".png"):
            return os.path.join(ROOT, "icons", name)
    if p == "/manifest.json":
        return os.path.join(ROOT, "manifest.json")
    if p == "/cam.html":
        return os.path.join(ROOT, "cam.html")
    # v1.13：AI 额度账户页（只电脑端用；key 只写本机 apps.json，不上传）
    if p == "/keys":
        return os.path.join(ROOT, "keys.html")
    return None


MIME = {".html": "text/html; charset=utf-8", ".png": "image/png",
        ".json": "application/json; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        # 文本类响应（JSON / HTML / JS）在客户端支持时用 gzip 压一遍，
        # 2 秒一轮的轮询能省 ~75% 流量；图片本来就是压缩格式，不碰。
        gz = False
        if (len(body) >= 512
                and not ctype.startswith("image/")
                and "android.package-archive" not in ctype   # v1.10：APK 是二进制，不能 gzip（Java 不自动解）
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()):
            try:
                body = gzip.compress(body, 6)
                gz = True
            except Exception:
                pass
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Accept-Encoding")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        # v1.61：鉴权失败限速 —— 同 IP 连续失败 N 次锁 5 分钟。
        # 本机（127.0.0.1）不参与限速：托盘/看板自己高频调，锁住会自锁。
        src = self.client_address[0] if self.client_address else ""
        remote = src not in ("127.0.0.1", "::1")
        if remote and pair_auth.is_locked(src):
            return False
        ok = self.headers.get("X-Token", "") == TOKEN
        if remote:
            if ok:
                pair_auth.success(src)
            else:
                pair_auth.fail(src)
        return ok

    def _authed_any(self, query):
        """<img> 带不了请求头，所以图标接口额外允许 ?k= 传 token。

        v1.67：先查 ?k=，命中就直接放行，**不能先调 _authed()**。
        原来先 _authed() 再 fallback，图标请求带正确 ?k= 时 _authed() 仍会
        pair_auth.fail(src) +1 —— 主页 9 个图标 ×2 种路径一次加载就攒满
        FAIL_LIMIT(10)，把手机自己 IP 锁 5 分钟，随后所有 API 403 →
        页面 offline() 重载 → 又一批图标 fail → 死循环黑屏（v1.66 实测）。
        """
        if parse_qs(query).get("k", [""])[0] == TOKEN:
            return True
        return self._authed()

    def _license_blocked(self, kind):
        """v0.28：Pro 媒体接口门控。返回 True 时响应已发出，调用方直接 return。

        只拦真正输出媒体内容的接口；/api/cam/status、/api/mic/status、/api/stats
        属于免费看板，照样返回，否则手机连状态都看不见、会误以为电脑挂了。
        """
        if license_core.allowed(kind):
            return False
        self._send(403, json.dumps(
            {"error": "license_locked", "need": kind,
             "license": license_core.public_status()}, ensure_ascii=False))
        return True

    def _stream_mjpeg(self):
        """一直往客户端推 JPEG 帧，OBS 的媒体源 / <img> 都能直接吃"""
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            for chunk in cam_bridge.mjpeg_iter():
                self.wfile.write(chunk)
                self.wfile.flush()
        except Exception:
            pass            # 客户端关了 / OBS 重连，正常现象

    def _protocol_reject(self):
        """v1.10：新 APK 在 UA 里报协议版本；对不上就拒绝并给明确更新页。

        老 APK（v1.09 及以前）没有这个 UA，按兼容放行。
        更新接口本身要放行，否则用户连「去哪更新」的链接都点不动。
        """
        path = urlparse(self.path).path
        if path.startswith("/api/apk/"):
            return False
        m = _UA_PROTO.search(self.headers.get("User-Agent") or "")
        if not m or int(m.group(2)) == PROTOCOL_VERSION:
            return False
        apk_ver = escape(m.group(1))
        got = int(m.group(2))
        page = """<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>需要更新 AgentDash / Update required</title>
<style>body{background:#0b0f14;color:#e6edf3;font:16px/1.7 system-ui,sans-serif;
max-width:640px;margin:8vh auto;padding:0 22px}h1{color:#ff6b6b;font-size:24px}
code{background:#18202a;padding:2px 7px;border-radius:5px}a{color:#5cc8ff}
.box{background:#131a22;border:1px solid #2a3746;border-radius:12px;padding:18px 20px;margin:20px 0}</style>
<h1>需要更新手机 App / Update required</h1>
<div class="box">
<p>当前 APK 版本：<code>%s</code>，协议版本 <code>v%d</code>。</p>
<p>电脑端要求协议版本：<code>v%d</code>。版本对不上，为避免「连上了却没声音」，已拒绝连接。</p>
<p>请更新手机 App：打开 <a href="https://aivaultpro.com/agentdash">aivaultpro.com/agentdash</a>
下载安装最新 APK（或在 App 内点「检查更新」），装完再回来。</p>
<p>Current APK: <code>%s</code> (protocol v%d); this PC needs protocol v%d.
Please install the latest APK from aivaultpro.com/agentdash.</p>
</div></html>""" % (apk_ver, got, PROTOCOL_VERSION, apk_ver, got, PROTOCOL_VERSION)
        self._send(426, page.encode("utf-8"), "text/html; charset=utf-8")
        return True

    def do_GET(self):
        u = urlparse(self.path)
        if self._protocol_reject():
            return
        # 系统看门狗用的极简健康检查：无需 token、不碰代理、不依赖任何子系统
        if u.path == "/api/ping":
            return self._send(200, '{"ok":true,"ts":%d}' % int(time.time()))
        # v1.61：托盘开配对窗口（本机-only，无需 token —— 新设备本来就没有 token）
        # 只允许 127.0.0.1：局域网攻击者不能自己开窗口。托盘点菜单调这个。
        if u.path == "/api/pair/open":
            src = self.client_address[0] if self.client_address else ""
            if src not in ("127.0.0.1", "::1"):
                return self._send(403, '{"error":"local_only"}')
            until = pair_auth.open_window()
            return self._send(200, json.dumps(
                {"ok": True, "seconds": pair_auth.WINDOW_SECONDS,
                 "until": int(until)}, ensure_ascii=False))
        if u.path == "/api/pair/status":
            src = self.client_address[0] if self.client_address else ""
            if src not in ("127.0.0.1", "::1"):
                return self._send(403, '{"error":"local_only"}')
            return self._send(200, json.dumps({
                "open": pair_auth.window_open(),
                "remaining": pair_auth.window_remaining(),
                "pending": pair_auth.pending_list(),
            }, ensure_ascii=False))
        # ---- v0.44 → v1.61：配对口收紧 -------------------------------------
        # v1.61 安全修复：旧逻辑对任何局域网来源直接发 token，等于把鉴权拱手让人。
        # 新逻辑：
        #   · 带正确 token（X-Token / ?k=）= 已配对设备，直接放行（升级不锁门）；
        #   · 不带 token = 新设备，必须 PC 上有 2 分钟配对窗口，且用户在弹窗点了同意；
        #   · 窗口外 / 未确认 / 拒绝 / 超时一律 403，响应体绝不含 token。
        # 老 APK（没有 token 缓存）要走一次配对窗口，更新说明里写清。
        if u.path == "/api/pair":
            src = self.client_address[0] if self.client_address else ""
            if not is_lan_ip(src):
                return self._send(403, '{"error":"lan_only"}')
            if pair_auth.is_locked(src):
                return self._send(403, '{"error":"rate_limited"}')
            # 已配对：请求自带正确 token → 自愈放行，不受窗口管辖
            carried = (self.headers.get("X-Token", "")
                       or parse_qs(u.query).get("k", [""])[0])
            if carried and carried == TOKEN:
                pair_auth.success(src)
                return self._send(200, json.dumps({"token": TOKEN},
                                                  ensure_ascii=False))
            # 轮询已确认的请求 —— v1.63：必须在「窗口还开着」判断之前处理。
            # 用户在窗口最后几秒点了同意、窗口随后到期，这条批准仍应能取走一次；
            # 批准本身已经过「窗口内申请 + PC 人工点同意」两道，不靠窗口兜底。
            nonce = parse_qs(u.query).get("poll", [""])[0]
            if nonce:
                # 一次性消费：nonce 已批准、未过期、来源 IP 与申请 IP 一致才发
                if pair_auth.take_approved(nonce, src):
                    pair_auth.success(src)
                    return self._send(200, json.dumps({"token": TOKEN},
                                                      ensure_ascii=False))
                return self._send(403, '{"error":"pair_pending"}')
            # 新设备：必须窗口开着
            if not pair_auth.window_open():
                pair_auth.fail(src)
                return self._send(403, '{"error":"pair_locked"}')
            # 新建待确认请求，PC 弹窗问用户（授权状态在 pair_auth 里，
            # 弹窗线程异步写回 _approved set）
            nonce = secrets.token_hex(8)
            if not pair_auth.create_request(src, nonce):
                pair_auth.fail(src)
                return self._send(403, '{"error":"pair_locked"}')
            threading.Thread(target=_pair_prompt,
                             args=(nonce, src), daemon=True).start()
            return self._send(200, json.dumps(
                {"pending": True, "poll": nonce, "ip": src},
                ensure_ascii=False))
        # ---- v1.10：APK 自更新元数据 + 下载 --------------------------------
        # APK 是免费的，下载接口不加鉴权；只从本机随包目录读，不接受任何路径参数。
        if u.path in ("/api/apk/latest", "/api/apk/download"):
            import hashlib
            apk = os.path.join(PROJ, "apk", "dist", "agent-dash.apk")
            if not os.path.isfile(apk):
                return self._send(404, '{"error":"no apk"}')
            if u.path == "/api/apk/download":
                with open(apk, "rb") as f:
                    return self._send(200, f.read(),
                                      "application/vnd.android.package-archive")
            try:
                mani = open(os.path.join(PROJ, "apk", "AndroidManifest.xml"),
                            encoding="utf-8").read()
                vc = int(re.search(r'android:versionCode="(\d+)"', mani).group(1))
                vn = re.search(r'android:versionName="([^"]+)"', mani).group(1)
            except Exception:
                vc, vn = 0, "unknown"
            h = hashlib.sha256()
            with open(apk, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            host = self.headers.get("Host") or ("127.0.0.1:%d" % PORT)
            return self._send(200, json.dumps({
                "versionCode": vc, "versionName": vn, "protocol": PROTOCOL_VERSION,
                "sha256": h.hexdigest(), "size": os.path.getsize(apk),
                "download_url": "http://%s/api/apk/download" % host,
            }, ensure_ascii=False))
        # ---- v0.41 → v1.04：版本检查（仍然只读，不下载）-------------------
        # 免 token：只回公开版本信息；清单 URL 是代码常量，不读请求参数。
        # v1.04 改走 updater.check()，它顺手把下载所需字段暂存在父目录，
        # 老清单缺 sha256/size 时 status=unavailable，提示继续隐藏，不会乱下。
        if u.path == "/api/update/check":
            import update_check
            s = updater.check()
            m = s.get("manifest") or {}
            return self._send(200, json.dumps({
                "ok": s.get("status") in ("available", "latest"),
                "has_update": s.get("status") == "available",
                "current": s.get("current", ""), "latest": s.get("latest", ""),
                "page": m.get("page") or update_check.DEFAULT_PAGE,
                "note": m.get("note") or s.get("error", ""),
                "checked_at": s.get("checked_at", 0),
            }, ensure_ascii=False))
        # v1.04：托盘 / 设置页读下载进度与状态（带 token）
        if u.path == "/api/update/status":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            return self._send(200, json.dumps(updater.state(), ensure_ascii=False))
        # ---- v0.27：PC 端安装引导页 + 本机 APK 分发 ------------------------
        # 只下载了电脑端的用户，托盘会把他带到 /setup；这个页面不需要 token。
        if u.path == "/setup":
            import setup_page
            # v1.61：token 不再对任何局域网来源直接显示。
            # 只有「已配对（URL 带正确 ?k=）」或「配对窗口开着且用户已确认」才给；
            # 其余来源看到的是无 token 的普通安装引导页 —— 堵住 /setup 泄凭证。
            src = self.client_address[0] if self.client_address else ""
            carried = parse_qs(u.query).get("k", [""])[0]
            # v1.63：窗口开着**不再**等于可信。原来 trusted 带 pair_auth.window_open()，
            # 窗口一开任何局域网设备直接 GET /setup 就能拿到 token，PC 点同意形同虚设。
            # 现在只认两种：本机（127.0.0.1/::1）或已配对（URL 带正确 ?k=）。
            # 新设备一律走 /api/pair 的「窗口 + PC 确认」流程。
            local = src in ("127.0.0.1", "::1")
            trusted = local or (bool(carried) and carried == TOKEN)
            pair_token = TOKEN if (is_lan_ip(src) and trusted) else ""
            return self._send(200, setup_page.render(
                current_locale(), local_ips(), token=pair_token, port=PORT),
                "text/html; charset=utf-8")
        # ---- v0.40：PC 端主界面 -------------------------------------------
        # 和 /setup 一样免 token；只有 URL 带**正确** ?k= 时，页面才用 X-Token
        # 拉实时状态。绝不把 TOKEN 注入到不带 token 的 HTML（局域网会泄 token）。
        if u.path == "/desktop":
            import desktop_page
            q = parse_qs(u.query)
            lg = (q.get("lang", [""])[0] or "").strip().lower()
            if not lg.startswith(("zh", "en")):
                lg = current_locale()
            tk = q.get("k", [""])[0]
            tk = tk if tk == TOKEN else ""
            host = self.headers.get("Host") or ("127.0.0.1:%d" % PORT)
            addr = ""
            try:
                # v0.42：这里原本有一句 `import netinfo`。它让 netinfo 在整个
                # do_GET 作用域里变成局部变量，导致 /api/cam/status、
                # /api/mic/status、/api/net 等分支在没走到本分支时访问全局
                # netinfo 直接 UnboundLocalError（连接被断开，客户端 Empty reply）。
                # 模块顶部已 import netinfo，此处直接用即可。
                order = (netinfo.info() or {}).get("order") or []
                if order:
                    addr = ("http://%s:%d/?k=%s" % (order[0], PORT, TOKEN) if tk
                            else "http://%s:%d/" % (order[0], PORT))
            except Exception:
                addr = ""
            return self._send(200, desktop_page.render(lg, tk, host, addr),
                              "text/html; charset=utf-8")
        # ---- v0.43：iPhone「添加到主屏幕」专用引导页 -----------------------
        # 和 /setup /desktop 一样免 token 就能看到说明；只有 ?k= 与 TOKEN
        # 相等时才是「有效页」。页面 HTML 里绝不注入 TOKEN —— token 只存在
        # 于 URL，由页面 JS 自己从 location.search 读。这样匿名请求拿不到
        # 任何凭证，也避免把 token 写进缓存/Referer。
        if u.path == "/homescreen":
            q = parse_qs(u.query)
            lg = (q.get("lang", [""])[0] or "").strip().lower()
            if not lg.startswith(("zh", "en")):
                lg = current_locale()
            ok = q.get("k", [""])[0] == TOKEN
            body = homescreen_page.render(lg, ok).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
            return
        # ---- v0.30：付款成功页一键激活交接（仅本机回环）---------------------
        # 成功页跳 http://127.0.0.1:8865/license/redeem?code=AD3-... → 这里验签+在线绑定。
        # 只允许 127.0.0.1/::1，避免局域网其它设备触发；码本身绑定本机 fp，换机也用不了。
        if u.path == "/license/redeem":
            peer = self.client_address[0] if self.client_address else ""
            if peer not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                return self._send(403, '{"error":"loopback only"}')
            q = parse_qs(u.query)
            res = _activate_code((q.get("code", [""])[0] or "").strip(), False)
            ok = bool(res.get("ok"))
            zh = current_locale() != "en"
            if ok:
                title = "已激活 Pro" if zh else "Pro activated"
                body = ("激活成功，请回到 AgentDash 看板。" if zh
                        else "Activated. Return to your AgentDash dashboard.")
            else:
                ct = res.get("code", "")
                title = "激活未完成" if zh else "Activation failed"
                body = ("%s。可以在 AgentDash 设置页重试，或联系客服领人工码。" % _redeem_reason(ct, zh)) if zh \
                    else ("%s. Retry in AgentDash settings, or contact support for a manual code."
                          % _redeem_reason(ct, zh))
                # v0.36：ct 是远端发码服务回的 error，原样拼进 HTML 有注入风险
                body += ("<br><span style='font-size:11px;opacity:.45'>%s</span>"
                         % escape(str(ct))) if ct else ""
            html = ("<!doctype html><meta charset='utf-8'><title>%s</title>"
                    "<body style='font-family:system-ui;background:#0b0f14;color:#e6edf3;"
                    "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                    "<div style='text-align:center;max-width:440px'>"
                    "<h2 style='color:%s'>%s</h2><p style='color:#9fb0c0'>%s</p></div></body>"
                    ) % (title, ("#3fb950" if ok else "#f85149"), title, body)
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/download/AgentDash.apk":
            import autoinstall
            apk = autoinstall.apk_path()
            if not apk:
                return self._send(404, '{"error":"apk not found"}')
            try:
                with open(apk, "rb") as f:
                    data = f.read()
                # 直接写响应、不走 _send：避免文本 gzip 逻辑碰二进制 APK
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition",
                                 'attachment; filename="AgentDash.apk"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as e:
                return self._send(500, '{"error":"%s"}' % e)
        if u.path == "/api/stats":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            with LOCK:
                payload = dict(STATE)
            # v0.27：CPU 现读独立 1 秒线程的快照，不吃 STATE 的陈旧值
            payload["cpu"] = cpu_snapshot()
            payload["sys"] = SYSINFO
            # 音量必须现读：STATE 是 1.5 秒前的快照，拖完音量条再拿旧值
            # 回填，界面就会"跳回去"，看起来像调不动。
            payload["audio"] = collect_audio()
            payload["health"] = health_snapshot()
            # v1.13：更多硬件数据（后台 5s 采集的缓存快照，读不到的字段为 null + notes 原因）
            try:
                payload["hw"] = hwdata.collect()
            except Exception:
                pass
            # v0.28：免费看板也带一份精简授权状态，手机端只用来显示「已锁定」提示，
            # 不含设备码 / 公钥 / 激活码编号，也不在 APK 里放任何购买入口。
            payload["license"] = license_core.public_status()
            return self._send(200, json.dumps(payload, ensure_ascii=False))

        # ---- 手机摄像头 ----
        if u.path == "/api/cam/status":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            st = cam_bridge.status()
            # 补两个字段：当前推流走的是哪条链路（usb/wifi），以及给手机的候选主机顺序
            st["link"] = netinfo.link_of(st.get("client", ""))
            st["hosts"] = netinfo.info()["order"]
            return self._send(200, json.dumps(st, ensure_ascii=False))

        # ---- 手机麦克风 ----
        if u.path == "/api/mic/status":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            st = mic_bridge.status()
            st["link"] = netinfo.link_of(st.get("client", ""))
            return self._send(200, json.dumps(st, ensure_ascii=False))

        # 导出最近 10 秒的录音，用来验证"手机麦克风到底有没有声音进来"
        if u.path == "/api/mic/sample.wav":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            if self._license_blocked("mic"):     # v0.28 Pro 门控
                return
            try:
                path, samples, rate = mic_bridge.save_sample()
                with open(path, "rb") as f:
                    data = f.read()
                return self._send(200, data, "audio/wav")
            except Exception as e:
                return self._send(500, json.dumps(
                    {"error": str(e)}, ensure_ascii=False))

        # ---- 网络：USB 优先，WiFi 兜底 ----
        if u.path == "/api/net":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            d = netinfo.info()
            return self._send(200, json.dumps(
                {"usb": d["usb"], "wifi": d["wifi"], "order": d["order"],
                 "hosts": ",".join(d["order"])}, ensure_ascii=False))

        if u.path == "/api/cam/frame.jpg":
            # <img> 带不了请求头，和图标接口一样允许 ?k=
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            if self._license_blocked("camera"):   # v0.28 Pro 门控
                return
            data = cam_bridge.frame()
            if not data:
                return self._send(204, b"", "image/jpeg")
            return self._send(200, data, "image/jpeg")

        if u.path == "/api/cam.mjpg":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            if self._license_blocked("camera"):   # v0.28 Pro 门控
                return
            return self._stream_mjpeg()

        # ---- v0.08：单一语言包（UI 文案 + TTS 短语；切 LOCALE 即切语言）----
        if u.path == "/api/i18n":
            q = parse_qs(u.query)
            loc = q.get("lang", [None])[0] or current_locale()
            return self._send(200, json.dumps(
                {"locale": i18n.normalize_locale(loc), "strings": i18n.ui_strings(loc)},
                ensure_ascii=False))

        # ---- v0.06：AI Agent 事件流（手机端只在前台拉）----
        if u.path == "/api/events":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            q = parse_qs(u.query)
            raw_after = q.get("after", [None])[0]
            raw_recent = q.get("recent", [None])[0]
            with EVENTS_LOCK:
                cursor = EVENTS_LAST_ID
            # v0.12：recent=N 只给状态页首屏补一次历史用——纯展示，
            # 不参与游标、不进播报队列（回前台仍然不补播）。
            if raw_recent is not None:
                try:
                    n = max(1, min(30, int(raw_recent)))
                except Exception:
                    n = 8
                return self._send(200, json.dumps(
                    {"cursor": cursor, "events": read_events(0, n)},
                    ensure_ascii=False))
            if raw_after is None:
                # 不带 after = 只对齐「此刻」的游标，绝不回放历史；回前台靠这个跳过离开期间事件
                return self._send(200, json.dumps(
                    {"cursor": cursor, "events": []}, ensure_ascii=False))
            try:
                after = int(raw_after)
            except Exception:
                after = cursor
            return self._send(200, json.dumps(
                {"cursor": cursor, "events": read_events(after)}, ensure_ascii=False))

        # ---- v0.07：HERMES L0 用量账本（只读本机库，永不接触 API KEY）----
        if u.path == "/api/usage":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            return self._send(200, json.dumps(
                hermes_l0.usage_snapshot(), ensure_ascii=False))

        # ---- v1.65：WorkBuddy 语音提示钩子状态（设置页卡片用，纯读）------
        if u.path == "/api/workbuddy/hook":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import workbuddy_hook
                return self._send(200, json.dumps(
                    workbuddy_hook.status(), ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # ---- v1.36：HERMES 通知钩子状态（设置页「HERMES 通知」卡片用）------
        # 纯读：不写 HERMES 的任何文件，只回「装没装 / 钩子写没写 / 白名单有没有」。
        if u.path == "/api/hermes/hook":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import hermes_hook
                return self._send(200, json.dumps(
                    hermes_hook.status(), ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # ---- v0.28：S3 授权状态（电脑端设置页用；APK 不渲染这块）----------
        if u.path == "/api/license/status":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            return self._send(200, json.dumps(
                license_core.status(), ensure_ascii=False))

        # ---- v1.09：兑换码系统状态 + 手动触发后台同步（验收用）-------------
        if u.path == "/api/voucher/status":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import voucher_core
                return self._send(200, json.dumps(voucher_core.status(), ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps({"error": str(e)}, ensure_ascii=False))
        if u.path == "/api/voucher/sync":   # v1.12 修复：原写 path 被 do_GET 内局部赋值遮蔽，见 1490 行
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import voucher_core
                res = voucher_core.report_used()
                return self._send(200, json.dumps(res, ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # ---- v1.13：AI 额度面板（用户自填 key 查询的快照，绝不含 key 本身）------
        if u.path == "/api/quota":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import quota_core
                return self._send(200, json.dumps(
                    quota_core.collect(), ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "providers": {}, "error": str(e)}, ensure_ascii=False))

        # ---- v1.13：AI 审批轮询（同源代理，手机 WebView 拉 pending 审批）--------
        if u.path == "/api/approval/poll":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            try:
                import approval_core
                q = parse_qs(u.query)
                since = (q.get("since") or ["0"])[0]
                res = approval_core.poll(since)
                return self._send(200, json.dumps(res, ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "approvals": [], "error": str(e)}, ensure_ascii=False))

        # ---- v1.08：匿名诊断回传（opt-in，默认关）------------------------------
        if u.path == "/api/diag/preview":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            return self._send(200, json.dumps(
                diagnostics.preview(), ensure_ascii=False))

        if u.path == "/api/config":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            return self._send(200, json.dumps(
                {"folder": FOLDER, "blocks": BLOCKS, "all_blocks": ALL_BLOCKS,
                 "block_sizes": _block_sizes(),
                 "default_folder": DEFAULT_FOLDER, "apps": APPS,
                 "haptic": CONFIG.get("haptic", True),
                 "mic_auto": CONFIG.get("mic_auto", True),
                 # v1.46：屏幕常亮，默认开（不动老用户原行为）
                 "keep_screen": CONFIG.get("keep_screen", True),
                 "auto_update": bool(CONFIG.get("auto_update", False)),
                 "diag_enabled": bool(CONFIG.get("diag_enabled", False)),
                 "usb_tether": CONFIG.get("usb_tether", "auto"),
                 # v1.38：字号档位（小 / 默认 / 大），默认 normal 不动
                 "font_scale": CONFIG.get("font_scale", "normal"),
                 # v1.13：只回「是否配置」，绝不回 key 本身（key 不下发手机）
                 "api_keys_configured": {
                     p: bool((CONFIG.get("api_keys") or {}).get(p))
                     for p in ("deepseek", "openrouter")
                 },
                 "diag_endpoint": CONFIG.get("diag_endpoint", ""),
                 "lang": current_locale(), "theme": current_theme(),
                 "refresh_ms": current_refresh()}, ensure_ascii=False))

        if u.path == "/api/folder":
            if not self._authed():
                return self._send(403, '{"error":"forbidden"}')
            q = parse_qs(u.query)
            path = (q.get("path", [""])[0] or FOLDER).replace("/", "\\")
            if not _inside(path, FOLDER):
                return self._send(403, '{"error":"out of folder"}')
            if not os.path.isdir(path):
                return self._send(404, '{"error":"no such folder"}')
            entries = []
            try:
                names = sorted(os.listdir(path), key=str.lower)
            except Exception as e:
                return self._send(500, json.dumps({"error": str(e)}))
            for name in names:
                full = os.path.join(path, name)
                if not os.path.isfile(full):
                    continue
                ext = os.path.splitext(name)[1].lower()
                if ext not in (".lnk", ".exe", ".url"):
                    continue
                disp = os.path.splitext(name)[0]
                if disp.lower().endswith(".exe"):
                    disp = disp[:-4]
                entries.append({
                    "name": disp, "file": name, "ext": ext,
                    "path": full.replace("\\", "/"),
                    "icon": "/api/icon?p=" + quote(full) + "&k=" + TOKEN,
                })
            # 先把图标抠好，否则弹层里一堆字母占位
            if entries:
                try:
                    from concurrent.futures import ThreadPoolExecutor
                    paths = [e["path"].replace("/", "\\") for e in entries]
                    with ThreadPoolExecutor(max_workers=6) as ex:
                        list(ex.map(icons_dyn.icon_png, paths))
                except Exception:
                    pass
            return self._send(200, json.dumps({"path": path, "entries": entries},
                                              ensure_ascii=False))

        if u.path == "/api/icon":
            if not self._authed_any(u.query):
                return self._send(403, '{"error":"forbidden"}')
            p = parse_qs(u.query).get("p", [""])[0].replace("/", "\\")
            if not p or not os.path.isfile(p) or \
                    os.path.splitext(p)[1].lower() not in (".lnk", ".exe", ".ico"):
                return self._send(404, '{"error":"not found"}')
            try:
                data = icons_dyn.icon_png(p)
            except Exception:
                data = None
            if not data:
                return self._send(404, '{"error":"no icon"}')
            return self._send(200, data, "image/png")

        path = safe_path(u.path)
        if path and os.path.exists(path):
            ext = os.path.splitext(path)[1].lower()
            with open(path, "rb") as f:
                data = f.read()
            if ext == ".html":
                # 把候选主机表直接写进页面，手机一打开就知道该先连哪个地址。
                # 这样就不用再发一次 /api/net 请求，少一个可能失败的环节。
                try:
                    data = data.replace(b"__AGENT_HOSTS__", netinfo.hosts_csv().encode("utf-8"))
                except Exception:
                    pass
                # v0.25：首屏就把主题写进 <html data-theme="...">，
                # 白底模式不会先闪一帧黑底；跟 __I18N__ 一样是服务端注入。
                try:
                    data = data.replace(b"__AGENT_THEME__", current_theme().encode("ascii"))
                except Exception:
                    pass
                # v0.28：授权面板按 UA 注入 DESKTOP 标志。
                # v1.09（方案 B）：手机端现在也能输兑换码（一个码两端通用），所以
                # 不再整段摘 DOM —— 改成前端按 DESKTOP=false 只隐藏「购买按钮 / 换绑 /
                # 设备码」这些电脑专属项，保留输码框。手机端依然没有购买入口。
                ua = (self.headers.get("User-Agent") or "").lower()
                desktop = not any(x in ua for x in
                                  ("android", "iphone", "ipad", "windows phone", "mobile"))
                try:
                    data = data.replace(b"__AGENT_DESKTOP__",
                                        b"true" if desktop else b"false")
                except Exception:
                    pass
                # v1.30：Play 版开关。APK 构建变体在 UA 末尾带 `play/1`（build.py --play），
                # 服务端据此注入 PLAY=true，前端把站外付费入口整个摘掉。
                # 普通版不带这个标记 → false，行为与之前完全一致。
                # 为什么走 UA 而不是 URL 参数：WebView 每个请求（含子资源）都带 UA，
                # 不用改 URL 拼接、也不会和 ?k= / ?lang= 打架。
                try:
                    play = "play/1" in ua
                    data = data.replace(b"__AGENT_PLAY__",
                                        b"true" if play else b"false")
                except Exception:
                    pass
                # v0.08：把当前语言的文案表直接写进页面，省一次请求、也不会闪烁
                try:
                    q = parse_qs(u.query)
                    loc = q.get("lang", [None])[0] or current_locale()
                    strings = i18n.ui_strings(loc)
                    if not desktop:
                        # v1.09（方案 B）手机端保留输码框，所以 lic_* 文案必须下发，
                        # 否则前端 T() 拿不到译文会直接显示键名（v1.23 实测：
                        # 设置页出现 lic_state_active / lic_rebind_left / lic_fp）。
                        # 只挡掉「购买入口」那一句，按钮本身前端按 DESKTOP=false 隐藏。
                        strings = {k: v for k, v in strings.items()
                                   if k != "lic_buy"}
                    data = data.replace(
                        b"__I18N__",
                        json.dumps(strings, ensure_ascii=False).encode("utf-8"))
                except Exception:
                    pass
            return self._send(200, data, MIME.get(ext, "application/octet-stream"))
        return self._send(404, '{"error":"not found"}')

    def do_POST(self):
        path = urlparse(self.path).path
        if self._protocol_reject():
            return
        # v1.13：审批决定走 /api/approval/<id>/decision，前缀放行（id 是动态段）
        _approval_decision = path.startswith("/api/approval/") and path.endswith("/decision")
        if path not in ("/api/launch", "/api/media", "/api/config",
                        "/api/events", "/api/hermes/selftest",
                        "/api/hermes/hook/install", "/api/hermes/hook/uninstall",
                        "/api/workbuddy/hook/install", "/api/workbuddy/hook/uninstall",
                        "/api/claude/selftest", "/api/license/activate",
                        "/api/license/open-buy", "/api/update/download",
                        "/api/update/install", "/api/diag/send",
                        "/api/approval/decide", "/api/approval/test") \
                and not _approval_decision:
            return self._send(404, '{"error":"not found"}')
        if not self._authed():
            return self._send(403, '{"error":"forbidden"}')
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, '{"error":"bad request"}')

        # v1.13：AI 审批 —— 电脑端同源代理（手机 WebView 不直连 Worker，CORS 只放行官网）
        if path in ("/api/approval/decide", "/api/approval/test") or _approval_decision:
            try:
                import approval_core
                if path == "/api/approval/test":
                    res = approval_core.create_test(
                        title=body.get("title"), description=body.get("description"),
                        agent=body.get("agent") or "openclaw",
                        ttl_seconds=body.get("ttl_seconds") or 120)
                else:
                    aid = (body.get("id") if path == "/api/approval/decide"
                           else path.split("/")[3])
                    res = approval_core.decide(aid, body.get("decision"))
                return self._send(200 if res.get("ok") else 400,
                                  json.dumps(res, ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # v0.06：最小验证入口。以后 HERMES 等 Agent 适配器也往这里写，
        # 由服务端统一算 speak 门控与单调 id，前端不信任客户端自报可播。
        if path == "/api/events":
            ev = append_event(body)
            if not ev:
                return self._send(400, '{"error":"empty event"}')
            return self._send(200, json.dumps(
                {"ok": True, "event": ev}, ensure_ascii=False))

        # v1.08：匿名诊断回传（用户点"发送反馈"才触发；opt-in 默认关）
        if path == "/api/diag/send":
            reason = str(body.get("reason") or "manual")[:40]
            return self._send(200, json.dumps(
                diagnostics.send(reason), ensure_ascii=False))

        # v1.01：手机端「在电脑上开通 Pro」按钮 → 让**电脑**弹出付款页。
        # 为什么不在手机里直接卖：APK 一直保持「无内购、无授权逻辑、无激活码输入」，
        # 只做导流；而且付款成功页要跳回 127.0.0.1:8865 才能自动激活，
        # 这个跳转只有在电脑浏览器里才成立。手机端只负责把入口点着。
        if path == "/api/license/open-buy":
            try:
                import webbrowser          # v1.01：只这里用，别污染模块级命名空间
                url = license_core.buy_url()
                opened = webbrowser.open(url)
            except Exception as e:
                return self._send(500, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))
            return self._send(200, json.dumps(
                {"ok": bool(opened), "url": url}, ensure_ascii=False))

        # v1.65：WorkBuddy 语音提示钩子的「接入 / 断开」。
        if path in ("/api/workbuddy/hook/install", "/api/workbuddy/hook/uninstall"):
            try:
                import workbuddy_hook
                res = (workbuddy_hook.install() if path.endswith("/install")
                       else workbuddy_hook.uninstall())
                res["status"] = workbuddy_hook.status()
                return self._send(200 if res.get("ok") else 400,
                                  json.dumps(res, ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # v1.36：HERMES 通知钩子的「接入 / 断开」。
        # 只在用户点了按钮之后才动 HERMES 的 config.yaml（会先备份）；
        # 这里不做任何自动安装，也不碰 HERMES 的库和 key。
        if path in ("/api/hermes/hook/install", "/api/hermes/hook/uninstall"):
            try:
                import hermes_hook
                res = (hermes_hook.install() if path.endswith("/install")
                       else hermes_hook.uninstall())
                res["status"] = hermes_hook.status()
                return self._send(200 if res.get("ok") else 400,
                                  json.dumps(res, ensure_ascii=False))
            except Exception as e:
                return self._send(200, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))

        # v0.07：L0 自检。从真实 state.db 取最近一条已结束会话，走适配器派生逻辑，
        # 让「库 -> 适配器 -> 事件流 -> 手机 TTS」能亲耳验证；不是手写假文本。
        if path == "/api/hermes/selftest":
            try:
                body_ev = hermes_l0.selftest_event()
            except Exception as e:
                return self._send(500, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))
            if not body_ev:
                return self._send(404, '{"error":"no ended session"}')
            ev = append_event(body_ev)
            return self._send(200, json.dumps(
                {"ok": True, "from": "HERMES state.db", "event": ev},
                ensure_ascii=False))

        # v0.15：Claude Code 自检。读最新会话文件里最后一条「回答结束」，
        # 走同一套派生逻辑；只取项目名，不碰对话内容。
        if path == "/api/claude/selftest":
            try:
                body_ev = claude_l0.selftest_event()
            except Exception as e:
                return self._send(500, json.dumps(
                    {"ok": False, "error": str(e)}, ensure_ascii=False))
            if not body_ev:
                return self._send(404, '{"error":"no session file"}')
            ev = append_event(body_ev)
            return self._send(200, json.dumps(
                {"ok": True, "from": claude_l0.status().get("root"), "event": ev},
                ensure_ascii=False))

        # ---- v0.28：S3 一次性在线激活 / 换绑 -------------------------------
        # 形状按未来官网发码服务定好：先本地验签（废码不浪费一次网络请求），
        # 再走 online_redeem 一次在线校验，最后把签名码写进本机授权档。
        # 之后所有校验都在本机完成，永久离线可用。
        if path == "/api/license/activate":
            res = _activate_code(body.get("code"), bool(body.get("rebind")))
            return self._send(200 if res.get("ok") else 400,
                              json.dumps(res, ensure_ascii=False))

        # v1.04：用户确认后才下载；真正切换由 /api/update/install 的独立 worker 完成
        if path == "/api/update/download":
            started = updater.start_download()
            return self._send(200 if started else 400, json.dumps(
                {"ok": started, "state": updater.state()}, ensure_ascii=False))
        if path == "/api/update/install":
            ok, msg = start_install_worker()
            return self._send(200 if ok else 400, json.dumps(
                {"ok": ok, "error": msg, "state": updater.state()}, ensure_ascii=False))

        if path == "/api/config":
            ok, msg = apply_config(body)
            return self._send(200 if ok else 400,
                              json.dumps({"ok": ok, "msg": msg,
                                          "folder": FOLDER, "blocks": BLOCKS,
                                          "apps": APPS,
                                          "haptic": CONFIG.get("haptic", True),
                                          "mic_auto": CONFIG.get("mic_auto", True),
                                          "keep_screen": CONFIG.get("keep_screen", True),
                                          "usb_tether": CONFIG.get("usb_tether", "auto"),
                                          "lang": current_locale(),
                                          "theme": current_theme(),
                                          "refresh_ms": current_refresh()}, ensure_ascii=False))

        if path == "/api/media":
            try:
                ok, msg = do_media(body.get("action", ""), body.get("value"))
            except Exception as e:
                ok, msg = False, str(e)
            # 审计：谁在什么时候写了多少（排查"音量自己乱跳"）
            try:
                lp = os.path.join(ROOT, "media.log")
                if os.path.exists(lp) and os.path.getsize(lp) > 64 * 1024:
                    os.remove(lp)          # 超过 64KB 就清一次，不会无限长大
                with open(lp, "a", encoding="utf-8") as f:
                    f.write("%s  %s %s  -> %s  from %s\n" % (
                        time.strftime("%H:%M:%S"), body.get("action"),
                        body.get("value"), collect_audio().get("vol"),
                        self.client_address[0]))
            except Exception:
                pass
            return self._send(200 if ok else 500,
                              json.dumps({"ok": ok, "msg": msg,
                                          "audio": collect_audio()}, ensure_ascii=False))

        app_id = body.get("id", "")
        app = next((a for a in APPS if a["id"] == app_id), None)
        if not app:
            return self._send(404, '{"error":"unknown app"}')
        try:
            ok, msg = launch(app)
        except Exception as e:
            ok, msg = False, str(e)
        return self._send(200 if ok else 500,
                          json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False))


def local_ips():
    """返回可用的局域网地址，USB 共享排最前，WiFi 次之，虚拟网卡垫底"""
    good, other = [], []
    # 先按 netinfo 的判定把 USB/WiFi 挑出来，剩下的交给 psutil 兜底
    kind_of = {}
    try:
        for it in netinfo.info()["items"]:
            kind_of[it["ip"]] = it["kind"]
    except Exception:
        pass
    try:
        for name, addrs in psutil.net_if_addrs().items():
            stats = psutil.net_if_stats().get(name)
            if stats and not stats.isup:
                continue
            for a in addrs:
                if a.family != socket.AF_INET:
                    continue
                ip = a.address
                if ip.startswith("127.") or ip.startswith("169.254."):
                    continue
                kind = kind_of.get(ip)
                if kind == "usb":
                    good.insert(0, ("USB共享", ip))
                elif kind == "wifi":
                    good.append(("WiFi", ip))
                elif ip.startswith("10.194.") or "以太网" in name or "Ethernet" in name:
                    good.append((name, ip))
                elif ip.startswith("192.168.") or "WLAN" in name or "Wi-Fi" in name:
                    good.append((name, ip))
                else:
                    other.append((name, ip))
    except Exception:
        pass
    seen, out = set(), []
    for name, ip in good + other:
        if ip in seen:
            continue
        seen.add(ip)
        out.append((name, ip))
    return out


# ------------------------------------------------------- 局域网自动发现
# 手机 App 记不住 IP 的时候就广播一句 "AGENTDASH?"，这里回一句
# "AGENTDASH!<ip>:<port>"。v0.44 起这里仍然只回地址、不回 token：
# 新 APK 拿到地址后自己走 GET /api/pair 取本机的随机 token；
# 只有遇到没有 /api/pair 的老版 PC（404）才会退回旧版内置的那枚值。
# 协议本身没变，老 APK 的「广播找电脑」照常可用。
DISCOVER_PORT = 8866
DISCOVER_REQ = b"AGENTDASH?"
DISCOVER_RSP = b"AGENTDASH!"


def local_ip_for(target):
    """问系统：要跟 target 通信，会走本机哪个地址"""
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((target, 1))          # UDP connect 不发包，只让系统选路由
        return s.getsockname()[0]
    except Exception:
        return None
    finally:
        if s:
            try:
                s.close()
            except Exception:
                pass


def discover_loop():
    s = None
    while True:
        try:
            if s is None:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("0.0.0.0", DISCOVER_PORT))
            data, addr = s.recvfrom(512)
            if not data.strip().upper().startswith(DISCOVER_REQ):
                continue
            # v1.60：按请求来源链路回地址，不再无条件 USB 优先。
            # 休眠恢复后 Windows 弹「USB 网络连接」确认框、用户没点之前，
            # RNDIS 网卡可能还挂着旧 IP 但实际不通：旧逻辑把这个 USB IP
            # 回给只有 WiFi 的手机，手机拿到连不上的地址一直卡在
            # 「正在寻找电脑」，必须手动点弹窗才恢复。
            # USB 网段来的请求仍回 USB（保留 USB 优先），WiFi 来的回 WiFi。
            ip = netinfo.reply_ip_for(addr[0],
                                      via=local_ip_for(addr[0]))
            if not ip:
                continue
            s.sendto(DISCOVER_RSP + f"{ip}:{PORT}".encode(), addr)
        except Exception:
            # 端口被占 / 网卡换IP 之类，等一会重建
            if s:
                try:
                    s.close()
                except Exception:
                    pass
            s = None
            time.sleep(2)


def _maybe_daemonize():
    """默认不 fork。双击 / Run 注册表 / 开机自启 本身就已经是独立进程，
    再 fork 只会多出一个 pythonw。仅当显式设 AGENTDASH_DAEMONIZE=1 时才 fork
    （保留给特殊场景用）。"""
    if os.environ.get("AGENTDASH_DAEMONIZE") != "1":
        return
    if os.environ.get("AGENTDASH_DAEMON") == "1":
        return
    try:
        env = dict(os.environ)
        env["AGENTDASH_DAEMON"] = "1"
        # CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB(0x01000000)
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | 0x01000000
        subprocess.Popen([sys.executable, os.path.abspath(__file__)],
                         env=env, creationflags=flags)
    except Exception:
        return
    sys.exit(0)


# --------------------------------------------------- ZoomCam 随看板一起启动
# OBS Virtual Camera 本身是个"空壳"设备：没有程序往里喂帧，Zoom / 微信 / Teams
# 选中它就是黑屏或者干脆打不开。ZoomCam 就是那个喂帧的进程。
# 看板一起来就顺手把它拉起来，省得每次还要单独点一次。
# 只在这里拉一次（+15 秒补一次），这样用户手动「停止Zoom摄像头」不会被偷偷拉回去。
ZOOMCAM_PY = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "zoomcam", "zoomcam.py")
ZOOMCAM_LOCK = 38999


def _port_alive(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.4)
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def zoomcam_boot():
    """看板起来后把 ZoomCam 拉起（它自带单实例锁，重复启动会自己退出）"""
    if not os.path.exists(ZOOMCAM_PY):
        return
    for delay in (4, 15):
        time.sleep(delay)
        if _port_alive(ZOOMCAM_LOCK):
            return
        try:
            # 0x08000000 CREATE_NO_WINDOW | 0x00000008 DETACHED_PROCESS
            subprocess.Popen([sys.executable, ZOOMCAM_PY],
                             creationflags=0x08000000 | 0x00000008,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True)
            print("  ZoomCam 已随看板启动（虚拟摄像头数据源）")
        except Exception as e:
            print("  ZoomCam 启动失败:", e)


# ------------------------------------------------ 健康状态（给状态页最右栏用）
MIC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mic")
MIC_STATUS = os.path.join(MIC_DIR, "mic.status.json")


def health_snapshot():
    """摄像头 / 麦克风 / 链路 三个状态，一次给全。

    麦克风优先读进程内 mic_bridge 的实时状态（手机 MicService 推过来的），
    它不在跑的时候再退回去看 mic/mic.status.json —— 这样以后哪怕换成外部脚本
    写这个文件（比如接别的音源），看板也能亮。
    """
    st = cam_bridge.status()
    link = netinfo.link_of(st.get("client", ""))
    n = netinfo.info()

    mic = {"on": False, "device": "", "level": 0.0, "sink": ""}
    try:
        ms = mic_bridge.status()
        if ms.get("on"):
            mic["on"] = True
            mic["device"] = ms.get("device") or "手机麦克风"
            mic["level"] = float(ms.get("level") or 0)
            mic["sink"] = ms.get("sink") or ""
    except Exception:
        pass

    if not mic["on"]:
        try:
            if os.path.exists(MIC_STATUS):
                with open(MIC_STATUS, "r", encoding="utf-8") as f:
                    m = json.load(f)
                if isinstance(m, dict):
                    mic["device"] = str(m.get("device", "") or "")
                    mic["level"] = float(m.get("level", 0) or 0)
                    mic["sink"] = str(m.get("sink", "") or "")
                    fresh = time.time() - float(m.get("ts", 0) or 0) < 8
                    mic["on"] = bool(m.get("on")) and fresh
        except Exception:
            pass

    return {
        "cam": {"on": bool(st.get("on")), "link": link,
                "fps": st.get("fps", 0), "client": st.get("client", ""),
                "error": st.get("error", "")},
        "mic": mic,
        "net": {"usb": n["usb"], "wifi": n["wifi"]},
    }


# ---- v0.28：Pro 桥启动门控 -------------------------------------------------
# 门控点在「拉起桥之前」，不是拉起之后再补一道判断：
# cam_bridge / mic_bridge 一旦 start() 就会 bind 8868/8869 并拉起独立音频进程，
# 之后再来拦就晚了。未授权（试用过期且没激活码）时这两个桥根本不启动。
# 激活成功后 ensure_bridges() 会立刻补启动，用户不用重启电脑端。
_BRIDGE_STARTED = {"camera": False, "mic": False}
_BRIDGE_LOCK = threading.Lock()


def ensure_bridges():
    with _BRIDGE_LOCK:
        if license_core.allowed("camera") and not _BRIDGE_STARTED["camera"]:
            cam_bridge.start()
            _BRIDGE_STARTED["camera"] = True
        if license_core.allowed("mic") and not _BRIDGE_STARTED["mic"]:
            mic_bridge.start()
            _BRIDGE_STARTED["mic"] = True


def license_guard():
    """20 秒巡检：激活后自动补起桥；授权中途失效时由桥内部自己的检查收口。"""
    while True:
        time.sleep(20)
        try:
            ensure_bridges()
        except Exception:
            pass


def _cam_on_now():
    """cam 此刻是否真在推（有帧进来才算），作为"昨晚意图"的记录源。"""
    try:
        return bool(cam_bridge.status().get("on"))
    except Exception:
        return False


def _mic_on_now():
    try:
        return bool(mic_bridge.status().get("on"))
    except Exception:
        return False


def wake_boot():
    """v1.05：开机/服务启动后，先起意图记录，再按昨晚意图 adb 唤起手机。

    延迟 3 秒：等两个桥 bind 完、授权门控就绪，唤起后手机来连才不会被门控挡掉。
    USB 常插场景下手机端收到 cam.start/mic.start 会立刻退待机重连（秒级）。
    """
    time.sleep(3)
    # 未授权时唤起也没用（手机来连会被门控挡掉），等用户激活后本次会话不主动唤，
    # 但意图记录线程仍在跑，激活后手机端/网页手动开一次即可继续。
    if not (license_core.allowed("camera") or license_core.allowed("mic")):
        print("wake_boot: not licensed, skip intent wake", flush=True)
        return
    woke = wake.wake_once(mic_auto=bool(CONFIG.get("mic_auto", True)))
    print("wake_boot: intent-driven wake = %s" % woke, flush=True)


def start_wake():
    """由 main() 调用：常驻记录意图 + 开机按意图唤起。未授权时不记录也不唤起。"""
    threading.Thread(target=wake.intent_loop, args=(_cam_on_now, _mic_on_now),
                     daemon=True).start()
    threading.Thread(target=wake_boot, daemon=True).start()


def _activate_code(code, rebind=False):
    """统一激活入口（POST /api/license/activate 与 GET /license/redeem 共用）。

    v0.32 三种串分流（对齐发码服务真实契约）：
      voucher  付款成功页带来的兑换凭证（随机串）→ 在线换回 license → 再验签
      license  服务器签发的 `b64u(payload).b64u(sig)` → 本地验签 + 比对设备指纹
      ad3      本地签名码（v0.28 自用/测试）→ 本地验签，不联网
    换绑一律走服务器（一码一机的账在服务端）。
    """
    code = str(code or "").strip()
    if not code:
        return {"ok": False, "code": "empty"}
    # v1.09：推广兑换码（AGENTDASH-XXXX-XXXX-XXXX）走本地哈希清单 + 签名验真，
    # 与付款凭证（也叫 voucher，但那是随机串走在线换码）不是一回事，先分流。
    if re.match(r"^AGENTDASH-", code, re.I):
        import voucher_core
        got = voucher_core.redeem(code)
        if got.get("ok"):
            ensure_bridges()      # 与付款激活一致：立刻补起 Pro 桥
        return got
    kind = license_core.detect_kind(code)
    if kind == "voucher":
        got = license_core.redeem_voucher(code)
        if not got.get("ok"):
            err = got.get("error") or "online_failed"
            # v0.36：以前不管什么失败都说「检查网络」，凭证已用过会被误导。
            # 跟交接页共用同一张人话表，中文/英文一起走。
            return {"ok": False, "code": err,
                    "msg": _redeem_reason(err, current_locale() != "en")}
        code = got["license"]
        kind = "license"
    try:
        claims = license_core.verify_any(code)
    except license_core.LicenseError as e:
        return {"ok": False, "code": e.code, "msg": e.msg}
    if rebind and kind == "license":
        r = license_core.online_redeem(code, license_core.fingerprint(), rebind=True)
        if not r.get("ok"):
            return {"ok": False, "code": r.get("error") or "online_failed",
                    "msg": "换绑失败，请检查网络或联系客服"}
        newer = (r.get("raw") or {}).get("license")
        if newer:                      # 服务器可能回一张新指纹的 license
            code = str(newer).strip()
            try:
                claims = license_core.verify_any(code)
            except license_core.LicenseError as e:
                return {"ok": False, "code": e.code, "msg": e.msg}
    try:
        st = license_core.activate(code, rebind=rebind, online_ok=True, claims=claims)
    except license_core.LicenseError as e:
        return {"ok": False, "code": e.code, "msg": e.msg}
    ensure_bridges()        # 激活成功立刻补起桥，不用重启电脑端
    return {"ok": True, "status": st, "kind": kind,
            "online_mode": "online" if license_core.ACTIVATION_URL else "local"}


# v0.31：交接页是付完钱才看到的页面，不能把 `bad_code` 这种内部错误码直接甩给客户。
# 这里把码归成人话，原始码留在下一行小字里，客服排查时还能用。
_REDEEM_REASONS = {
    "empty":         ("没有拿到激活码", "No activation code"),
    "bad_code":      ("激活码无效，请核对是否复制完整", "Invalid code, check it was copied fully"),
    "bad_ver":       ("激活码版本不支持，请更新电脑端", "Unsupported code version, update the PC app"),
    "bad_sig":       ("激活码无效或被篡改", "Invalid or tampered code"),
    "bad_body":      ("激活码无效", "Invalid code"),
    "bad_iat":       ("激活码签发时间异常，请检查电脑时间", "Code timestamp invalid, check your clock"),
    "bad_fp":        ("设备码异常，请重启电脑端后重试", "Device id error, restart the PC app"),
    "fp_mismatch":   ("这个码已绑定另一台电脑", "This code is bound to another PC"),
    "already_bound": ("这个码已绑定另一台电脑", "This code is bound to another PC"),
    "quota_exceeded":("本月换绑次数已用完", "Monthly rebind limit reached"),
    "bad token":     ("兑换凭证无效或已过期，请联系客服", "Voucher invalid or expired, contact support"),
    "invalid_token": ("兑换凭证无效或已过期，请联系客服", "Voucher invalid or expired, contact support"),
    "no_license":    ("服务器没有返回激活码，请联系客服", "Server returned no license, contact support"),
    "offline":       ("激活需要联网校验一次，请检查网络", "Activation needs one online check, check network"),
    "online_failed": ("联网校验失败，请稍后重试或联系客服", "Online check failed, retry or contact support"),
    # v0.36：发码服务 409 的原文是 "token already used"（客户刷新成功页必遇）。
    # 精确键 + 归一化键都留一份，服务端换成下划线/大写也不会掉回「激活未完成」。
    "token already used": ("这枚兑换凭证已经用过了，换电脑请联系客服重新发码",
                           "This voucher was already used. Contact support for a new code"),
    "token_already_used": ("这枚兑换凭证已经用过了，换电脑请联系客服重新发码",
                           "This voucher was already used. Contact support for a new code"),
    "already_used":       ("这枚兑换凭证已经用过了，换电脑请联系客服重新发码",
                           "This voucher was already used. Contact support for a new code"),
    "http_409":           ("这枚兑换凭证已经用过了，换电脑请联系客服重新发码",
                           "This voucher was already used. Contact support for a new code"),
    "bad_token":          ("兑换凭证无效或已过期，请联系客服", "Voucher invalid or expired, contact support"),
}


def _redeem_reason(code, zh=True):
    raw = str(code or "")
    pair = _REDEEM_REASONS.get(raw)
    if not pair:
        # v0.36：错误码大小写 / 空格 / 下划线不统一时再查一次归一化形式
        pair = _REDEEM_REASONS.get(raw.strip().lower().replace(" ", "_"))
    if pair:
        return pair[0] if zh else pair[1]
    return ("激活未完成" if zh else "Activation failed")


# v0.47：单实例独占锁端口。Windows 上 HTTPServer.allow_reuse_address=True
# 与 UDP 的 SO_REUSEADDR 会让第二个 server.py 也绑上 8865/8866，
# 实测休眠恢复后两个进程并存：TCP 落这个、UDP 落那个，看板时通时断。
# 在启动任何线程之前抢独占端口，抢不到就静默退出，保证只有一个完整实例。
INSTANCE_LOCK_PORT = 39002
_INSTANCE_LOCK = None


def acquire_instance_lock():
    """抢进程独占锁；成功返回必须长期持有的 socket，失败返回 None。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Windows 专有：禁止别的进程重复绑定，SO_REUSEADDR 的对立面。
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", INSTANCE_LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def main():
    _maybe_daemonize()
    global _INSTANCE_LOCK
    _INSTANCE_LOCK = acquire_instance_lock()
    if _INSTANCE_LOCK is None:
        print(f"已有看板实例在运行（独占锁端口 {INSTANCE_LOCK_PORT}），本次退出")
        return
    global SYSINFO
    SYSINFO = collect_sysinfo()
    threading.Thread(target=loop_cpu, daemon=True).start()   # v0.27：CPU 独立 1s 采样
    import autoinstall       # v0.27：只用包内 adb 自动装手机端，不要求用户预装环境
    threading.Thread(target=autoinstall.loop, daemon=True).start()
    threading.Thread(target=loop_collect, daemon=True).start()
    threading.Thread(target=phone_loop, daemon=True).start()
    threading.Thread(target=discover_loop, daemon=True).start()
    # v0.28：改成授权门控后的启动；未激活且试用过期时两个桥都不拉起。
    ensure_bridges()
    start_wake()             # v1.05：记录推流意图 + 开机按意图 adb 唤起手机
    threading.Thread(target=license_guard, daemon=True).start()
    threading.Thread(target=zoomcam_boot, daemon=True).start()
    hermes_l0.start(append_event, LOG_DIR)   # v0.07：HERMES 只读轮询（事件 + 用量）
    claude_l0.start(append_event, LOG_DIR)   # v0.15：Claude Code 只读轮询（事件）

    srv = None
    for _ in range(20):          # 最多等 10 秒（开机自启和手动双击撞一起时）
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
            srv.daemon_threads = True  # 客户端断开不阻塞关停
            break
        except OSError as e:
            srv = None
            # v1.52：WinError 10013 = 端口被 Windows 保留段独占（Hyper-V/WSL 动态预留），
            # 重试一万次也绑不上，且跟「已被别的实例占用」是两码事 —— 直接退出并说清原因，
            # 别再伪装成「端口已被占用，看板应该已经在运行了」误导排查。
            if getattr(e, "winerror", None) == 10013:
                print(f"端口 {PORT} 被 Windows 保留段独占（WinError 10013），重试无效")
                print("备选端口也全被占了（dashboard/.port 可看上次用的是哪个）。")
                print("治本：以管理员运行 tools/fix_port_reserve.bat（或双击桌面同名 bat），")
                print("      它会恢复动态端口范围并重启 winnat，然后重新启动看板即可。")
                return
            time.sleep(0.5)
    if srv is None:
        # 开机自启和手动启动撞一起时，后启动的这个安静退出
        print(f"端口 {PORT} 已被占用，看板应该已经在运行了")
        return

    # v1.52：绑成功了才记端口 —— watchdog / tray 靠这个文件认服务在哪。
    # 8865 正常时这一步等于清掉残留的 .port，让状态回到默认。
    portcfg.save(PORT)

    print("=" * 62)
    print("  AGENT 控制台已启动")
    print("=" * 62)
    if PORT != portcfg.BASE:
        print(f"  注意：{portcfg.BASE} 被 Windows 保留段独占，本实例改用 {PORT}")
        print("        手机端靠自动发现跟随，不用重装 APK；")
        print(f"        想恢复 {portcfg.BASE}：管理员运行 tools/fix_port_reserve.bat")
        print("-" * 62)
    ips = local_ips()
    print("  手机浏览器打开这个地址（带 token，只需打开一次）:")
    for name, ip in ips:
        print(f"    http://{ip}:{PORT}/?k={TOKEN}     [{name}]")
    if not ips:
        print("    (没找到局域网地址，检查一下网络连接)")
    print()
    print(f"  白名单应用: {', '.join(a['name'] for a in APPS)}")
    print("  按 Ctrl+C 停止")
    print("=" * 62)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
