# -*- coding: utf-8 -*-
"""手机麦克风 → 电脑

手机端（APK 里的 MicService）用 AudioRecord 采 48kHz/16bit/单声道原始 PCM，
一条 TCP 长连接推到电脑 8869。这里收下来做三件事：

  1. 写 mic/mic.status.json —— 看板左栏那个麦克风图标靠它点亮
  2. 送进虚拟声卡（VB-Cable 的 "CABLE Input"），转录 App 选 "CABLE Output" 就能当麦克风
  3. 在内存里留最近 10 秒，随时能导出 wav 验一下到底有没有声音

协议：
    连上先发 20 字节 "AGENTMIC" + rate(4) + ch(2) + bits(2) + frameMs(4)，全部大端；
    之后每帧 4 字节长度 + PCM。
"""
import array
import json
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time
import wave

# v0.39：adb 控制端口统一 15037，绕开 Windows 保留段里的 5037
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adb_port                                  # noqa: E402
try:                                             # v1.62：桥的 token（见 bridge_auth）
    import bridge_auth                           # noqa: E402
    bridge_auth.configure_from_env()
except Exception:
    pass

try:
    import numpy as np
except Exception:                # 没 numpy 就退化成"直通"，不炸整个看板
    np = None


def _lic_ok(kind="mic"):
    """v0.28：Pro 门控。授权模块缺失 / 试用过期未激活 → 一律不放行（fail-closed）。

    看板进程和 mic_worker 独立进程都会调它；allowed() 自带 10 秒缓存，
    巡检类调用（5s / 15s / 30s）不会反复读盘验签。
    """
    try:
        import license_core
        return license_core.allowed(kind)
    except Exception:
        return False


PORT = 8869
MAGIC = b"AGENTMIC"
MAX_FRAME = 512 * 1024           # 单帧上限 512KB，超过当协议错乱
SAMPLE_SECONDS = 10              # 内存里留多少秒，够导出验证了

_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(_DIR, "dashboard", "apps.json")
MIC_DIR = os.path.join(_DIR, "mic")
STATUS_PATH = os.path.join(MIC_DIR, "mic.status.json")
SAMPLE_PATH = os.path.join(MIC_DIR, "mic-last.wav")

# ---- 进程模型 ----
# 麦克风必须跑在**独立进程**里，不能和看板共用解释器。
# 原因：看板每 1.5 秒做一次全量系统采集，其中 psutil.net_io_counters 在这台机器上
# 要 2.3~5 秒（23 个网卡、含 15 个 Hyper-V 虚拟交换机 + 一堆 WFP 过滤驱动），
# 而且**全程占着 GIL** —— 实测后台线程整整停顿 1293ms。
# 同进程时，音频回调和收包线程每几秒就被冻一次，再多缓冲也救不回来。
# 拆开以后 GIL 彻底隔离，抖动缓冲才能压到 100ms 级。
STANDALONE = os.environ.get("AGENTMIC_STANDALONE") == "1"
_WORKER = os.path.join(_DIR, "dashboard", "mic_worker.py")
_PYW = os.path.join(_DIR, "runtime", "python", "pythonw.exe")

# ---- 传输策略：只认 USB（用户明确要求，不走 WiFi）----
# 手机上 rndis0 那条链路才算 USB；WiFi 来的连接直接拒掉，免得"偷偷退到无线"。
USB_ONLY = True
ADB = os.path.join(_DIR, "platform-tools", "adb.exe")
_SVC = "com.agentdash.app/.MicService"

_LOCK = threading.Lock()
_STATE = {
    "on": False, "client": "", "device": "", "rate": 0, "ch": 0,
    "frames": 0, "since": 0.0, "level": 0.0, "kbps": 0.0,
    "sink": "", "sink_ok": False, "error": "",
}
_CONN_SEQ = 0
_CUR_CONN = 0
# v1.45：当前活跃连接 socket。新连接接管时要主动关掉上一条，否则两个 App
# （换包名后旧包未卸）会各推一路到同一个 VB-CABLE，码率翻倍、丢帧一半、识别变差。
_CUR_SOCK = None
_RECENT = []                     # 最近 3 秒 (时间, 字节)，算码率
_SAMPLE = []                     # 最近 SAMPLE_SECONDS 秒的 PCM 块
_SAMPLE_BYTES = 0
_SAMPLE_RATE = 48000

_stream = None                   # sounddevice 输出流（喂虚拟声卡）
_stream_rate = 0                 # 实际打开的采样率
_stream_ch = 1                   # 实际打开的声道数
_sink_name = ""
_sink_tried = 0.0
_last_status_write = 0.0
_last_wav = 0.0
_last_spawn = 0.0

# 接收线程 → 声卡回调 的环形缓冲（抖动缓冲）。
#
# 之前踩过的两个坑，这里都修掉了：
#   1) "收到就同步写声卡"：声卡一卡，recv 停住 → TCP 反压 → 手机端丢帧 → 断断续续。
#   2) 自己开线程按 sleep 节奏 write：实测手机是**成串到达**的（最大空档 0.6s），
#      突发一来队列瞬间涨满，之后按实时速率消费永远追不回来 → 队列一直顶在 80 帧、
#      延迟 1.6 秒且持续丢最旧帧，听感还是断。
#
# 现在改成：声卡用 callback 自己来取（设备时钟驱动，不靠 sleep 猜时间），
# 队列只当"蓄水池"：水位低于 _JITTER_FILL 先憋着不出声（攒够再播），
# 高于 _QUEUE_MAX 就丢最旧的，把延迟锁死在 _QUEUE_MAX 以内。
# 预缓冲深度是**延迟的主要来源**，所以按实测空档分布来定，不拍脑袋：
#   GIL 修好（setswitchinterval 0.001）之后，60 秒里帧到达空档分布是
#   <40ms 291749 次 / 40-80ms 1766 / 80-160ms 57 / >160ms **0 次**
#   即最长空档 <160ms，10 帧(200ms) 已经有 40ms 余量。
# 之前取 22 帧(440ms) 是为了兜 GIL 争抢时代的 0.54s 空档，那个前提已经不成立了。
_JITTER_FILL = 8                 # 8 × 20ms = 160ms 预缓冲
_QUEUE_TARGET = 8                # 水位回落到 160ms
_QUEUE_MAX = 18                  # 上限 360ms，超了丢最旧的
_outq = queue.Queue(maxsize=120)
_last_arrival = 0.0              # 上一帧到达时刻（测断流）
_gap_cnt = 0                     # 到达间隔 > 40ms 的次数（丢帧/卡顿指标）
_gap_max = 0.0                   # 最大到达间隔（秒）
_gap_hist = [0, 0, 0, 0, 0, 0]   # 空档分布：<40 / 40-80 / 80-160 / 160-320 / 320-640 / >640 ms
_under_cnt = 0                   # 声卡回调要不到数据的次数（真断口）
_drop_cnt = 0                    # 因水位过高被丢掉的帧数
_prime_gen = 0                   # 每来一条新连接 +1，通知回调重新攒缓冲
_primed = False                  # 回调是否已经攒够预缓冲、开始出声
_wbuf = None                     # 回调里上一帧没喂完的样本
_cb_calls = 0                    # 回调被调用的次数（诊断：声卡实际时钟）
_cb_frames = 0                   # 回调累计要走的样本数（诊断：声卡实际时钟）

# 声卡引擎缓冲。看板进程很忙（CPU 60%+、26 个线程），Python 回调要抢 GIL，
# 偶尔会被挤掉一两个周期；缓冲给足才有余量，挤掉的那次由缓冲兜住，不会变成静音洞。
_SINK_BLOCK = 960                # 20ms 一个回调周期
_SINK_LATENCY = 0.10             # 引擎缓冲：请求 100ms，PortAudio 实际报 120ms。
                                 # 别往 0.05 压：实测 70ms 时每秒 11 次欠载，而且欠载会
                                 # 反过来抢 GIL，把收包线程也拖垮（队列 0↔17 锯齿）。


# ---------------------------------------------------------------- 虚拟声卡

# VB-Cable 各个版本的入口设备名不一样，只认这一族关键词，不认死某一个名字：
#   旧版：CABLE Input (VB-Audio Virtual Cable)
#   2024 版（16ch）：扬声器 (VB-Audio Virtual Cable) / CABLE In 16 Ch (...)
_CABLE_HINTS = ("virtual cable", "vb-audio", "cable input", "cable in")


def _find_cables():
    """按"最可能喂进虚拟线"的优先级，返回候选端点列表 [(idx, name, out_ch)]。

    打分逻辑：
      +8  WASAPI（共享模式原生 48k，声道数不会和驱动打架）
      -2  MME（老接口，16 声道端点常常开不起来）
      +6  2 声道（最省事，虚拟线本来只用前两路）
      -3  16 声道端点
    找不到就返回空列表，调用方会依次尝试下一个候选。
    """
    try:
        import sounddevice as sd
    except Exception:
        return []
    want = (os.environ.get("AGENTDASH_MIC_SINK") or "").lower()
    try:
        apis = {i: a["name"] for i, a in enumerate(sd.query_hostapis())}
    except Exception:
        apis = {}
    cands = []
    for i, d in enumerate(sd.query_devices()):
        ch = d["max_output_channels"]
        if ch < 1:
            continue
        nm = d["name"]
        low = nm.lower()
        if want:
            if want not in low:
                continue
        else:
            if not any(h in low for h in _CABLE_HINTS):
                continue
            # WDM-KS 的 "VB-Audio Point" 端点常驻会抢独占，跳过
            if "point" in low:
                continue
        api = apis.get(d["hostapi"], "")
        score = 10
        if api == "Windows WASAPI":
            score += 8
        elif api == "MME":
            score -= 2
        if ch == 2:
            score += 6
        elif ch == 1:
            score += 3
        elif ch >= 16:
            score -= 3
        if "16 ch" in low or "16ch" in low:
            score -= 2
        cands.append((score, i, nm, ch))
    cands.sort(key=lambda x: (-x[0], x[1]))
    return [(i, nm, ch) for _, i, nm, ch in cands]


def _cb(outdata, frames, tinfo, status):
    """声卡回调：设备时钟来要多少给多少，队列里不够就补静音。

    这里的节奏完全由声卡决定（10ms 一个周期），不存在"用 sleep 猜时间"导致的漂移；
    要不到数据 = 上游真断流，记一次 underrun，方便在状态里看断了几次。
    """
    global _wbuf, _under_cnt, _primed, _prime_gen
    try:
        _fill(outdata, frames)
    except Exception:
        # 回调里抛异常会让 PortAudio 直接掐掉整条流，兜住
        outdata[:] = 0
        _under_cnt += 1


def _fill(outdata, frames):
    global _wbuf, _under_cnt, _primed, _cb_calls, _cb_frames
    _cb_calls += 1
    _cb_frames += frames
    if not _primed:
        if _outq.qsize() < _JITTER_FILL:
            outdata[:] = 0
            return
        _primed = True
    need = frames
    got = 0
    parts = []
    if _wbuf is None or _wbuf.size == 0:
        _wbuf = None
    while got < need:
        if _wbuf is None:
            try:
                _wbuf = np.frombuffer(_outq.get_nowait(), dtype="<i2")
            except queue.Empty:
                break
        take = need - got
        if take > _wbuf.size:
            take = _wbuf.size
        parts.append(_wbuf[:take])
        _wbuf = _wbuf[take:]
        if _wbuf.size == 0:
            _wbuf = None
        got += take
    if got:
        buf = parts[0] if len(parts) == 1 else np.concatenate(parts)
        outdata[:got, 0] = buf
        if outdata.shape[1] > 1:
            outdata[:got, 1:] = buf[:, None]
    if got < need:
        outdata[got:, :] = 0
        _under_cnt += 1


def _ensure_sink(rate):
    """打开虚拟声卡。候选端点依次试，采样率对不上就退一个能开的。

    blocksize 固定 480 帧（48k 下 10ms）：WASAPI 共享模式的最小周期，
    比 blocksize=0 的默认缓冲小很多，语音通话的延迟主要就省在这里。
    """
    global _stream, _sink_name, _sink_tried, _stream_rate, _stream_ch, _wbuf, _primed
    if _stream is not None:
        return True
    if time.time() - _sink_tried < 15:      # 失败后 15 秒内不重复试
        return False
    _sink_tried = time.time()
    cands = _find_cables()
    if not cands:
        with _LOCK:
            _STATE["sink"] = ""
            _STATE["sink_ok"] = False
            _STATE["error"] = ("没找到虚拟声卡（VB-CABLE）：请重启电脑；仍不行请重装官方原版 "
                               "https://vb-audio.com/Cable/ / Not found: reboot or reinstall VB-CABLE")
        return False
    try:
        import sounddevice as sd
    except Exception:
        return False
    err = ""
    for idx, name, out_ch in cands:
        ch = 2 if out_ch >= 2 else 1
        for r in (rate, 48000, 44100, 16000):
            st = None
            try:
                _wbuf = None
                _primed = False
                st = sd.OutputStream(samplerate=r, channels=ch, dtype="int16",
                                     device=idx, blocksize=_SINK_BLOCK,
                                     latency=_SINK_LATENCY, callback=_cb)
                st.start()
                _stream, _stream_rate, _stream_ch = st, r, ch
                _sink_name = name
                with _LOCK:
                    _STATE["sink"] = name
                    _STATE["sink_ok"] = True
                    _STATE["error"] = ""
                return True
            except Exception as e:
                err = "%s @%d" % (str(e)[:60], r)
                try:
                    if st is not None:
                        st.stop()
                        st.close()
                except Exception:
                    pass
    _stream = None
    with _LOCK:
        _STATE["sink"] = cands[0][1]
        _STATE["sink_ok"] = False
        _STATE["error"] = ("虚拟声卡打不开: %s" % err)[:90]
    return False


def _close_sink():
    global _stream
    try:
        if _stream is not None:
            _stream.stop()
            _stream.close()
    except Exception:
        pass
    _stream = None


# ---------------------------------------------------------------- 收数据

def _rms(pcm):
    """16bit 小端 PCM 的 RMS，归一到 0~1（乘 4 让说话时表能明显跳）。

    以前是纯 Python 逐样本循环，一帧 960 个样本 × 每秒 50 帧 × 2 次调用，
    GIL 被占住的时间足够把声卡回调挤掉（实测回调只有 93.7 次/秒，掉了 6% 的音频）。
    改成 numpy 之后单次调用降到几十微秒，不再和音频线程抢 GIL。
    """
    n = len(pcm) // 2 * 2
    if n <= 0:
        return 0.0
    try:
        if np is not None:
            a = np.frombuffer(pcm[:n], dtype="<i2").astype(np.float32)
            v = float(np.sqrt(np.mean(a * a))) / 32768.0
        else:
            a = array.array("h")
            a.frombytes(pcm[:n])
            s = 0
            for v0 in a:
                s += v0 * v0
            v = (s / len(a)) ** 0.5 / 32768.0
        return min(1.0, v * 4.0)
    except Exception:
        return 0.0


_LIMIT_KNEE = 0.75      # 峰值超过满刻度的 75% 开始软压
_LIMIT_TOP = 0.94       # 压完最高到 94%，留一点余量

# ---- 软件 AGC（桌面 50cm 近场语音通话）----
# 上一版是按"远场转录"调的（上限 +42dB、目标 -16dBFS），人坐在桌前正常说话会过冲，
# 底噪也被一起抬起来。语音通话要的是"人声清楚 + 不说话时绝对安静"：
#   目标 -20dBFS、上限 +33dB（48x）、噪声门抬到 0.0006（实测环境底噪约 0.0003）。
AGC_TARGET = 0.16       # 目标包络（内部，满刻度 = 1.0）。实测语音稳态落在 -26dBFS，
                        # 抬到 0.16 后约 -22dBFS，微信里音量正常又不顶
# 50cm 桌面实测：真实 RMS 只有 0.0008~0.002（远场 + 手机 MEMS 灵敏度低）。
# 原来上限 64 倍（+36dB）不够 —— 实测输出只有 0.05，比目标低 8dB，微信里就是"声音小"。
# 抬到 160 倍（+44dB），同时允许往下压（AGC_MIN_GAIN），否则大声段原样放过、大小声差 18dB。
AGC_MAX_GAIN = 160.0    # 最多放大 160 倍（+44dB）
AGC_MIN_GAIN = 0.30     # 最多压到 0.3 倍（-10dB），让大声和轻声落在同一档
AGC_UP = 0.25           # 增益上升（释放）：慢一点，别把底噪"抽"上来
AGC_DOWN = 0.60         # 增益下降（攻击）：快一点，突然大声立刻压住
# 门限按"房间底噪"动态定，别写死：实测底噪真实 RMS ≈0.00035，轻声说话 ≈0.0008。
# 写死 0.0016 会把轻声整段判成静音（门一直关着，听起来就是"没声/断续"）。
NOISE_FLOOR = 0.00070   # 下限（房间再静也不会低于这个）
GATE_HOLD = 0.20        # 关门保持 0.2s：只做兜底，字尾主要靠软扩展器的平方律保住
GATE_ATTEN = 0.04       # 完全关门后的残留增益（-28dB），把底噪压到 -40dBFS 左右
GATE_SMOOTH = 0.25      # 门**关**时每帧走 25%（慢，防"咔"）
GATE_OPEN = 0.85        # 门**开**时每帧走 85%（快，2 帧=40ms 就到位）
                        # 之前开合同一个速率：从 0.04 爬到 0.95 要 12 帧(240ms)，
                        # 每句话的第一个字都被"淡入"，听感就是"一开口有点延迟"。
_agc_gain = 1.0
_gate = 1.0             # 当前门开度 0..1（平滑量）
_last_voice = 0.0       # 上次检测到语音的时刻（噪声门的保持时间用）
_floor = 0.0004         # 跟踪到的房间底噪（真实 RMS），门限按它动态定
_agc_lvl = 0.0          # AGC 用的平滑包络（快起慢落），不拿单帧瞬时 RMS 当依据


def _agc(pcm):
    """把 50cm 桌面拾到的小信号拉到固定目标 RMS。int16 小端进、int16 小端出。

    三条规则，专治"断断续续"：
      1. 静音时**保持增益**（不降回 1.0）——否则每句话开头都要重新爬升，听起来"吃字"；
      2. 噪声门用**平滑开合**（每帧最多走 25%），不是硬切，避免"咔"；
      3. 增益在**帧内线性过渡**（linspace），消除每 20ms 一个台阶造成的粗糙感。
    """
    global _agc_gain, _gate, _last_voice, _floor, _agc_lvl
    try:
        import numpy as np
    except Exception:
        return pcm
    n = len(pcm) // 2 * 2
    if n <= 0:
        return pcm
    a = np.frombuffer(pcm[:n], dtype="<i2").astype(np.float32)
    rms = float(np.sqrt((a * a).mean())) / 32768.0

    # 底噪跟踪：掉下去立刻跟，涨上去极慢（免得被说话本身拉高，把门限顶到语音之上）
    if rms < _floor:
        _floor += (rms - _floor) * 0.30
    else:
        _floor += (rms - _floor) * 0.0015
    thr = max(NOISE_FLOOR, _floor * 2.0)

    now = time.time()
    voiced = rms >= thr
    if voiced:
        _last_voice = now

    # 软扩展器，不是硬门：按"离门限多远"给开度（低于门限按平方衰减）。
    # 硬门 + 保持时间有两个毛病：句子之间的换气被整段放大成"嘶"，字尾又容易被切掉。
    # 平方律的好处是门限附近只有轻微衰减（字尾保住），离得远才压到 GATE_ATTEN。
    r = 1.0 if thr <= 0 else min(1.0, rms / thr)
    gt = GATE_ATTEN + (1.0 - GATE_ATTEN) * (r * r * r)
    if voiced or (now - _last_voice) <= GATE_HOLD:
        gt = max(gt, GATE_ATTEN + (1.0 - GATE_ATTEN) * (r * r) ** 0.5)

    gate_prev = _gate
    # 开得快、关得慢：开口要立刻到位（否则第一个字被淡入），收尾才需要平滑。
    _gate += (gt - _gate) * (GATE_OPEN if gt > _gate else GATE_SMOOTH)

    # 增益的依据用**平滑包络**，不是这一帧的瞬时 RMS：
    # 语音帧间本来就有 ±6dB 起伏，拿瞬时值算目标会让增益每帧乱跳（实测输出在
    # 0.024~0.35 之间甩，还削顶）。
    # 包络是**瞬时攻击 + 慢释放**（峰值跟随）：响的帧立刻记下来，安静了才慢慢落。
    # 这样 want 只由"最近听到的最大音量"决定，不会随帧间起伏抖；
    # 同时第一个字不会被淡入（之前攻击系数 0.35，要 3~5 帧才追上，听感就是"开口慢半拍"）。
    # 包络 = 快攻击 + 慢释放。攻击 0.6：开口 2 帧(40ms)就追上，不再"淡入"；
    # 释放 0.12（时间常数 ~160ms）：大声之后接轻声能较快恢复，又不会随帧间起伏抖。
    if _agc_lvl <= 0:
        _agc_lvl = rms
    else:
        k = 0.60 if rms > _agc_lvl else 0.12
        _agc_lvl += (rms - _agc_lvl) * k

    if voiced:
        want = AGC_TARGET / max(_agc_lvl, 1e-6)
        want = min(max(want, AGC_MIN_GAIN), AGC_MAX_GAIN)
    else:
        want = _agc_gain            # 静音：增益原地保持，下一句立刻有量

    # 峰值保护：**乘上增益之后**的峰值不能超过 0.9。
    # 之前这里写成了拿输入峰值跟 0.9 比，等于没保护 —— 大声时增益 150 直接把信号
    # 推进软限幅器，输出 RMS 冲到 0.47、峰值 0.94，听起来就是"爆/糊"。
    # 只夹这一帧的 g0/g1，不动 AGC 状态：AGC 会在这几帧内自己把增益降下来。
    peak = float(np.abs(a).max()) / 32768.0
    cap = (0.90 / peak) if peak > 1e-6 else AGC_MAX_GAIN

    rate = AGC_DOWN if want < _agc_gain else AGC_UP
    gain_prev = _agc_gain
    _agc_gain += (want - _agc_gain) * rate

    g0 = min(gain_prev * gate_prev, cap)
    g1 = min(_agc_gain * _gate, cap)
    ramp = np.linspace(g0, g1, a.size, dtype=np.float32)
    out = a * ramp
    return np.clip(out, -32768, 32767).astype("<i2").tobytes()


def _soft_limit(pcm):
    """软限幅：近距离说话峰值会冲到满刻度，硬削顶会出刺耳谐波。

    用 tanh 软拐点：0.75 以下完全不动，往上渐近到 0.94，永远不会削平。
    没超阈值就原样返回，几乎不耗 CPU。
    """
    try:
        import numpy as np
    except Exception:
        return pcm
    n = len(pcm) // 2 * 2
    if n <= 0:
        return pcm
    a = np.frombuffer(pcm[:n], dtype="<i2").astype(np.float32) / 32768.0
    ax = np.abs(a)
    if float(ax.max()) <= _LIMIT_KNEE:
        return pcm
    span = 1.0 - _LIMIT_KNEE
    t = np.clip((ax - _LIMIT_KNEE) / span, 0.0, None)
    shaped = _LIMIT_KNEE + span * np.tanh(t)
    out = np.sign(a) * np.minimum(shaped, _LIMIT_TOP)
    return np.clip(out * 32768.0, -32768, 32767).astype("<i2").tobytes()


# ---- 时钟漂移补偿 ----
# 手机麦克风的晶振和电脑声卡的晶振不是同一个，实测手机每秒给 48267 个样本（标称 48000），
# 快 0.56%。不补偿的话缓冲每分钟涨 300ms，撞上限就得丢帧 → 隔几分钟"卡"一下。
# 做法：按实测比例做线性插值重采样（0.5% 的音高变化听不出来），让两边速率对齐。
_dr_ratio = 1.0                  # 输出/输入 样本数比例，<1 表示要把音频压短
_dr_in = 0                       # 累计进来的样本数（诊断用）
_dr_at = 0.0                     # 上次更新比例的时刻
_dr_lsum = 0                     # 水位累加（算 5 秒平均水位）
_dr_ln = 0                       # 水位采样次数
_dr_pos = 0.0                    # 重采样读取相位（跨帧保持，避免每帧接缝）
_dr_hist = [0.0, 0.0]            # 上一帧最后两个样本（跨帧插值用）


def _drift_resample(a):
    """按 _dr_ratio 对一帧 int16 样本做线性插值重采样，相位跨帧连续。

    跨帧插值必须留**两个**历史样本：相位可能落在 -1.x，只留一个的话
    np.interp 会把负坐标夹到边界，每帧接缝处就多跳半个样本（听感是轻微"咔"）。
    坐标系说明：本帧样本坐标 0..N-1；拼上两个历史样本后 src[j] 对应坐标 j-2。
    """
    global _dr_pos, _dr_hist
    N = a.size
    if N < 2:
        return a
    if abs(_dr_ratio - 1.0) < 2e-4:          # 漂移可忽略，直通
        _dr_hist = [float(a[-2]), float(a[-1])]
        _dr_pos = 0.0
        return a
    src = np.empty(N + 2, dtype=np.float32)
    src[0] = _dr_hist[0]
    src[1] = _dr_hist[1]
    src[2:] = a
    step = 1.0 / _dr_ratio
    n = int(np.floor((N - 1 - _dr_pos) / step)) + 1
    if n <= 0:
        _dr_pos -= N
        return a[:0]
    idx = _dr_pos + np.arange(n, dtype=np.float64) * step
    out = np.interp(idx + 2.0, np.arange(N + 2, dtype=np.float64), src)
    _dr_pos = idx[-1] + step - N             # 换到下一帧的坐标系
    _dr_hist = [float(a[-2]), float(a[-1])]
    return np.clip(out, -32768, 32767).astype("<i2")


def _drift_track(n_in):
    """用水位做闭环，慢慢微调重采样比例。

    一开始想直接算"声卡吃掉的样本 / 手机送来的样本"，但那个比值被缓冲水位污染：
    连接刚建立时缓冲从 0 涨到 22 帧，那部分样本被算成"没被吃掉"，比例一下被拉低到
    下限，反而把缓冲抽干。改成直接盯水位做积分控制：
    水位偏高 → 说明产出多了 → 比例往小调一点；偏低反之。每 5 秒动 0.07%/帧。
    """
    global _dr_ratio, _dr_in, _dr_at, _dr_lsum, _dr_ln
    _dr_in += n_in
    _dr_lsum += _outq.qsize()
    _dr_ln += 1
    now = time.time()
    if _dr_at == 0.0:
        _dr_at = now
        return
    if now - _dr_at < 5.0 or _dr_ln < 50:
        return
    avg = float(_dr_lsum) / _dr_ln
    _dr_lsum = 0
    _dr_ln = 0
    _dr_at = now
    err = avg - _QUEUE_TARGET
    if abs(err) < 3.0:               # 水位正常，别乱动（噪声带）
        return
    err = max(-10.0, min(10.0, err))
    _dr_ratio *= (1.0 - 0.00025 * err)
    _dr_ratio = min(1.03, max(0.97, _dr_ratio))


def _to_stream_format(pcm):
    """把手机来的 48k 单声道 PCM 变成声卡要的采样率（声道数在回调里复制）。"""
    if _stream_rate == _SAMPLE_RATE or np is None:
        return pcm
    n = len(pcm) // 2 * 2
    if n <= 0:
        return pcm
    a = np.frombuffer(pcm[:n], dtype="<i2")
    if a.size < 2:
        return pcm
    k = max(1, int(round(a.size * float(_stream_rate) / _SAMPLE_RATE)))
    b = np.interp(np.linspace(0, a.size - 1, k), np.arange(a.size), a)
    return b.astype("<i2").tobytes()


def _enqueue(pcm):
    """入队 + 水位控制。队列只当蓄水池，延迟由 _QUEUE_MAX 封顶。

    手机是成串发的：一秒钟的帧可能在 0.1 秒里全到，水位会瞬间冲高。
    冲过上限就丢最旧的回到目标水位 —— 宁可偶尔少 20ms，也不让延迟越积越高
    （之前不做水位控制，队列一直顶在 1.6 秒，听感就是"慢半拍 + 断"）。
    """
    global _drop_cnt
    if _outq.qsize() >= _QUEUE_MAX:
        while _outq.qsize() > _QUEUE_TARGET:
            try:
                _outq.get_nowait()
                _drop_cnt += 1
            except Exception:
                break
    try:
        _outq.put_nowait(pcm)
    except queue.Full:
        _drop_cnt += 1


def _push(pcm):
    global _SAMPLE_BYTES
    raw_lv = _rms(pcm)              # 放大前的原始电平，排查用
    pcm = _agc(pcm)                 # 先把远场的小信号拉起来
    now = time.time()
    lv = _rms(pcm)
    with _LOCK:
        _STATE["on"] = True
        _STATE["frames"] += 1
        _STATE["gain"] = round(_agc_gain, 1)
        _STATE["floor"] = round(_floor, 6)
        _STATE["raw"] = round(raw_lv, 4)
        _STATE["level"] = round(0.65 * _STATE["level"] + 0.35 * lv, 3)
        _STATE["gap"] = _gap_cnt
        _STATE["gapmax"] = round(_gap_max, 3)
        _STATE["under"] = _under_cnt          # 声卡要不到数据的次数 = 真实断口
        _STATE["drop"] = _drop_cnt            # 因水位过高丢掉的帧
        _STATE["q"] = _outq.qsize()           # 当前缓冲深度（帧）
        _RECENT.append((now, len(pcm)))
        cut = now - 3.0
        while _RECENT and _RECENT[0][0] < cut:
            _RECENT.pop(0)
        if len(_RECENT) >= 2:
            span = max(0.2, _RECENT[-1][0] - _RECENT[0][0])
            _STATE["kbps"] = round(sum(b for _, b in _RECENT) / span * 8 / 1024.0, 0)
        # 滚动留最近 10 秒
        _SAMPLE.append(pcm)
        _SAMPLE_BYTES += len(pcm)
        cap = _SAMPLE_RATE * 2 * SAMPLE_SECONDS
        while _SAMPLE_BYTES > cap and _SAMPLE:
            _SAMPLE_BYTES -= len(_SAMPLE.pop(0))

    if _stream is not None:
        try:
            out = _to_stream_format(_soft_limit(pcm))
            if np is not None:
                a = np.frombuffer(out, dtype="<i2")
                _drift_track(a.size)
                out = _drift_resample(a).tobytes()
            _enqueue(out)
        except Exception:
            pass


def _write_status():
    global _last_status_write
    now = time.time()
    if now - _last_status_write < 0.7:
        return
    _last_status_write = now
    out = _status_local()
    out["ts"] = now
    try:
        os.makedirs(MIC_DIR, exist_ok=True)
        tmp = STATUS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        os.replace(tmp, STATUS_PATH)
    except Exception:
        pass


def _note_arrival():
    """记录帧到达间隔，用来定位"断断续续"到底断多长。

    只看次数和最大值不够 —— 决定抖动缓冲要开多大的是**空档有多长**，
    所以顺手记一个直方图：<40 / 40-80 / 80-160 / 160-320 / 320-640 / >640 ms。
    """
    global _last_arrival, _gap_cnt, _gap_max
    now = time.time()
    if _last_arrival:
        dt = now - _last_arrival
        if dt > 0.04:
            _gap_cnt += 1
            if dt > _gap_max:
                _gap_max = dt
            for k, edge in enumerate((0.08, 0.16, 0.32, 0.64, 1.28)):
                if dt < edge:
                    _gap_hist[k] += 1
                    break
            else:
                _gap_hist[5] += 1
        else:
            _gap_hist[0] += 1
    _last_arrival = now


def _serve_conn(conn, addr):
    global _CONN_SEQ, _CUR_CONN, _CUR_SOCK, _SAMPLE_RATE, _SAMPLE_BYTES
    global _last_arrival, _gap_cnt, _gap_max, _gap_hist, _under_cnt, _prime_gen
    global _dr_ratio, _dr_in, _dr_at, _dr_lsum, _dr_ln, _dr_pos, _dr_hist
    global _drop_cnt, _primed, _wbuf
    ip = addr[0]

    # 只收 USB 链路的连接。手机如果从 WiFi 连过来（比如从手机界面直接点开），
    # 这里直接关掉 —— 用户要的是"长期插 USB、绝不走无线"。
    if USB_ONLY:
        try:
            import netinfo
            link = netinfo.link_of(ip)
        except Exception:
            link = "usb"          # 判定失败就不拦，避免误伤
        if link != "usb":
            with _LOCK:
                _STATE["error"] = "拒绝非 USB 连接（%s）" % link
            try:
                conn.close()
            except Exception:
                pass
            return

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
        print("[mic_bridge] 老版 APK 在配对窗口内放行一次，请升级到 v1.61")
    conn.settimeout(60)   # 拉长接收超时：手机熄屏瞬间的采集停顿不至于立刻断连
    try:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # 收缓冲放大：进程被 GIL 挤住时，数据先堆在内核里，别让手机端反压
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 256 * 1024)
    except Exception:
        pass
    with _LOCK:
        _CONN_SEQ += 1
        my_id = _CONN_SEQ
        # v1.45：单活跃连接。旧包没卸时手机有两个 App 各推一路到 8869，
        # 原来两条连接都往同一个 VB-CABLE 写 → 码率翻倍、丢帧一半 → 识别差。
        # 新连接一旦握手成功就顶替旧连接：记下旧 socket，锁外关掉它，
        # 让它那条 recv 立刻报错退出（进它自己的 finally，且那里有 my_id 保护，
        # 不会误清新连接状态、也不会把新连接的声卡关掉）。
        old_sock = _CUR_SOCK
        _CUR_SOCK = conn
        _CUR_CONN = my_id
        _STATE.update({"on": True, "client": ip, "error": "", "since": time.time(),
                       "frames": 0, "level": 0.0, "kbps": 0.0})
        _RECENT.clear()
        _SAMPLE.clear()
    if old_sock is not None and old_sock is not conn:
        try:
            old_sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            old_sock.close()
        except Exception:
            pass
    _SAMPLE_BYTES = 0
    _last_arrival = 0.0
    _gap_cnt = 0
    _gap_max = 0.0
    _gap_hist = [0, 0, 0, 0, 0, 0]
    _dr_ratio = 1.0
    _dr_in = 0
    _dr_at = 0.0
    _dr_lsum = 0
    _dr_ln = 0
    _dr_pos = 0.0
    _dr_hist = [0.0, 0.0]
    _under_cnt = 0
    _drop_cnt = 0
    _prime_gen += 1
    _primed = False                     # 新连接：重新攒预缓冲
    _wbuf = None
    try:
        while True:
            _outq.get_nowait()          # 丢掉上一条连接残留的音频
    except Exception:
        pass

    buf = b""
    rate = 48000
    try:
        # 握手：20 字节
        while len(buf) < 20:
            chunk = conn.recv(65536)
            if not chunk:
                return
            buf += chunk
        if buf[:8] != MAGIC:
            raise ValueError("不是麦克风流（magic 不对）")
        rate = struct.unpack(">I", buf[8:12])[0] or 48000
        ch = buf[13]
        bits = struct.unpack(">H", buf[14:16])[0] or 16
        _SAMPLE_RATE = rate
        with _LOCK:
            _STATE["rate"] = rate
            _STATE["ch"] = ch
            _STATE["device"] = "手机麦克风 %dHz/%dbit" % (rate, bits)
        buf = buf[20:]
        _ensure_sink(rate)

        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            _note_arrival()
            buf += chunk
            while len(buf) >= 4:
                n = struct.unpack(">I", buf[:4])[0]
                if n <= 0 or n > MAX_FRAME:
                    raise ValueError("帧长度异常 %d" % n)
                if len(buf) < 4 + n:
                    break
                _push(buf[4:4 + n])
                buf = buf[4 + n:]
            _write_status()
    except Exception as e:
        with _LOCK:
            if _CUR_CONN == my_id:
                _STATE["error"] = str(e)[:90]
    finally:
        try:
            conn.close()
        except Exception:
            pass
        mine = False
        with _LOCK:
            if _CUR_CONN == my_id:
                mine = True
                if _CUR_SOCK is conn:
                    _CUR_SOCK = None
                _STATE["on"] = False
                _STATE["level"] = 0.0
                _STATE["kbps"] = 0.0
                _RECENT.clear()
        # v1.45：只有当前连接退出才关声卡。被顶替的旧连接退出时若也关，
        # 会把新连接正在用的 VB-CABLE 流一起关掉（原来的无条件 _close_sink 是隐患）。
        if mine:
            _close_sink()
        _write_status()


def _accept_loop():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("0.0.0.0", PORT))
    except OSError as e:
        # v1.52：同 cam_bridge，端口被 Windows 保留段独占时说清原因，别只抛裸 traceback。
        if getattr(e, "winerror", None) == 10013:
            print(f"[mic_bridge] 端口 {PORT} 被 Windows 保留段独占（WinError 10013），"
                  f"麦克风推流不可用；以管理员运行 tools/fix_port_reserve.bat 后重启看板。")
            return
        raise
    srv.listen(4)
    while True:
        try:
            conn, addr = srv.accept()
        except Exception:
            time.sleep(0.5)
            continue
        if not _lic_ok():            # v0.28：未授权连接直接关掉
            try:
                conn.close()
            except Exception:
                pass
            continue
        threading.Thread(target=_serve_conn, args=(conn, addr), daemon=True).start()


def _tick_loop():
    """每半秒刷一次状态；顺便看住虚拟声卡，掉了就自己再开一次"""
    global _last_wav
    while True:
        try:
            if _stream is None and _STATE.get("on"):
                _ensure_sink(_SAMPLE_RATE)
        except Exception:
            pass
        _write_status()
        # 每 2 秒把最近 10 秒的 PCM 落盘，看板进程要"试听"时直接读这个文件
        if time.time() - _last_wav >= 2.0 and _SAMPLE:
            _last_wav = time.time()
            try:
                save_sample()
            except Exception:
                pass
        time.sleep(0.5)


# ---------------------------------------------------------------- 守护（USB 自动重绑）

_ADB_NO_WIN = 0x08000000          # pythonw 下不弹黑窗
_last_push = 0.0                  # 上次给手机下发主机的时刻
_last_guard = 0.0                 # 上次检查默认播放设备的时刻
_cable_render_ids = set()         # 虚拟线自己的播放端点 ID（用来识别"被抢默认"）


def _adb(args, timeout=6):
    try:
        r = subprocess.run([ADB] + args, capture_output=True, timeout=timeout,
                           creationflags=_ADB_NO_WIN)
        return (r.stdout or b"").decode("utf-8", "ignore")
    except Exception:
        return ""


def _phone_present():
    return "\tdevice" in _adb(["devices"])


def _usb_host():
    try:
        import netinfo
        return netinfo.info().get("usb") or ""
    except Exception:
        return ""


def _push_host(host):
    """让手机 MicService 指向当前 USB 地址重连（幂等，重复下发只是重连一次）。"""
    out = _adb(["shell", "am", "start-foreground-service", "-n", _SVC,
                "-a", "mic.start", "--es", "host", host])
    return "Error" not in out


def _guard_render_default():
    """VB-Cable 装完会把自己设成默认播放设备，用户那边就是"音箱/微信全没声"。

    只在这个默认确实被虚拟线抢走时改回真扬声器；你自己换的播放设备一律不动。
    """
    global _cable_render_ids
    try:
        import sys as _sys
        tools = os.path.join(_DIR, "tools")
        if tools not in _sys.path:
            _sys.path.insert(0, tools)
        import audio_route as ar
    except Exception:
        return
    if not _cable_render_ids:
        _cable_render_ids = {eid for eid, n in ar.endpoints("render")
                             if n in ("CABLE In 16 Ch", "扬声器", "CABLE Input")}
        return
    eid, name = ar.defaults("render")[0]
    if eid not in _cable_render_ids:
        return
    for cid, cn in ar.endpoints("render"):
        if cid in _cable_render_ids:
            continue
        if "SONY" in cn or "扬声器" in cn or "Speakers" in cn:
            for role in (0, 1, 2):
                ar.set_default(cid, role)
            return


def mic_auto_enabled():
    """设置页的「麦克风自动开启」。存在看板的 apps.json 里，和独立进程共享。

    关掉后守护线程不再 adb 拉起手机 MicService —— 否则用户点「关」，
    20 秒内就会被这里重新打开（省电 / 不想录音时必须能真的关掉）。
    旧配置文件没有这个键时默认开，保持原来的行为。
    """
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return bool(json.load(f).get("mic_auto", True))
    except Exception:
        return True


def _supervisor_loop():
    """每 5 秒巡检一次：

    1. USB 地址变了 / 麦克风没连上 / 连的是旧网段 → 用新地址重新拉起手机服务；
       （设置页关掉「麦克风自动开启」时整段跳过）
    2. 每分钟看一眼默认播放设备，被虚拟线抢了就抢回来。
    """
    global _last_push, _last_guard
    while True:
        try:
            time.sleep(5)
            st = status()
            host = _usb_host()
            if host and mic_auto_enabled() and _lic_ok("mic"):  # v0.28 Pro 门控
                client = st.get("client") or ""
                same = bool(client) and client.rsplit(".", 1)[0] == host.rsplit(".", 1)[0]
                if not (st.get("on") and same):
                    if time.time() - _last_push >= 20 and _phone_present():
                        _last_push = time.time()
                        _push_host(host)
            if time.time() - _last_guard >= 60:
                _last_guard = time.time()
                _guard_render_default()
        except Exception:
            pass


def _worker_alive():
    """麦克风进程活着 = 状态文件在 6 秒内更新过。

    不用"连一下 8869"来判断：那条连接会被 accept 循环当成手机连接，
    白记一次协议错误。文件时间戳没有任何副作用。
    """
    try:
        with open(STATUS_PATH, encoding="utf-8") as f:
            return time.time() - float(json.load(f).get("ts") or 0) < 6
    except Exception:
        return False


def _spawn_worker():
    """把麦克风拉起来（独立进程）。已经在跑就不重复拉。

    不在这里等它就绪：worker 起来要开声卡 + 等手机连，可能十几秒，
    阻塞会把看板启动拖慢。_watch_worker 会负责重试。
    """
    if not _lic_ok("mic"):       # v0.28：未授权时不拉起独立音频进程
        return False
    if _worker_alive():
        return True
    try:
        import subprocess as sp
        env = dict(os.environ)
        env["AGENTMIC_STANDALONE"] = "1"
        exe = _PYW if os.path.exists(_PYW) else sys.executable
        flags = 0x00000008 if os.name == "nt" else 0          # DETACHED_PROCESS
        sp.Popen([exe, _WORKER], env=env, close_fds=True,
                 creationflags=flags,
                 stdout=sp.DEVNULL, stderr=sp.DEVNULL, stdin=sp.DEVNULL)
        return True
    except Exception:
        return False


def _watch_worker():
    """看板这边每 15 秒看一眼麦克风进程，死了就再拉起来（30 秒内只拉一次，防重复）。"""
    global _last_spawn
    while True:
        time.sleep(15)
        try:
            if _lic_ok("mic") and not _worker_alive() and time.time() - _last_spawn > 30:
                _last_spawn = time.time()
                _spawn_worker()
        except Exception:
            pass


def start():
    """看板进程调这个：麦克风在独立进程里跑，这里只负责把它拉起来。"""
    if not STANDALONE:
        _spawn_worker()
        threading.Thread(target=_watch_worker, daemon=True).start()
        return
    threading.Thread(target=_accept_loop, daemon=True).start()
    threading.Thread(target=_tick_loop, daemon=True).start()
    threading.Thread(target=_supervisor_loop, daemon=True).start()


def _status_local():
    """本进程真实采集到的状态（只有麦克风进程自己调）。"""
    with _LOCK:
        d = dict(_STATE)
    d["sink"] = _sink_name
    d["srate"] = _stream_rate
    d["sch"] = _stream_ch
    d["cb"] = _cb_calls
    d["cbf"] = _cb_frames
    d["hist"] = list(_gap_hist)
    d["drift"] = round(_dr_ratio, 5)
    # 延迟分项（毫秒），方便随时核对到底慢在哪一段
    try:
        d["lat_out"] = round(float(_stream.latency) * 1000) if _stream is not None else 0
    except Exception:
        d["lat_out"] = 0
    d["lat_buf"] = int(_outq.qsize() * 20)          # 抖动缓冲 = 队列帧数 × 20ms
    d["lat_phone"] = 50                              # 手机侧估算：HAL 20ms 缓冲 + 读取量化（audio_flinger: HAL frame count 960, 启动延迟 47ms）
    d["lat_total"] = int(d["lat_buf"] + d["lat_out"] + 20 + d["lat_phone"])
    return d


def status():
    """看板进程调这个：读麦克风进程写出的状态文件，拿到的字段和以前完全一样。"""
    if STANDALONE:
        return _status_local()
    try:
        with open(STATUS_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return {"on": False, "error": "麦克风进程未运行", "lat_total": 0}
    if time.time() - float(d.get("ts") or 0) > 6:      # 6 秒没更新 = 进程死了
        d["on"] = False
        d["error"] = "麦克风进程无响应"
    return d


def save_sample(path=None, seconds=None):
    """把最近这段 PCM 写成 wav，用来验证"到底有没有声音"。

    看板进程里调这个时，音频不在自己手上（在麦克风进程里），
    直接拿麦克风进程每秒刷新的那份滚动 wav。
    """
    seconds = seconds or SAMPLE_SECONDS
    if not STANDALONE:
        try:
            with wave.open(SAMPLE_PATH, "rb") as w:
                rate = w.getframerate()
                pcm = w.readframes(w.getnframes())
        except Exception:
            pcm, rate = b"", _SAMPLE_RATE
        path = path or os.path.join(MIC_DIR, "mic-last.wav")
        if os.path.abspath(path) != os.path.abspath(SAMPLE_PATH):
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(pcm)
        return path, len(pcm) // 2, rate
    with _LOCK:
        rate = _SAMPLE_RATE
        cap = int(rate * 2 * seconds)
        chunks = []
        total = 0
        for c in reversed(_SAMPLE):
            chunks.append(c)
            total += len(c)
            if total >= cap:
                break
        chunks.reverse()
    pcm = b"".join(chunks)[-cap:]
    path = path or os.path.join(MIC_DIR, "mic-last.wav")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return path, len(pcm) // 2, rate


if __name__ == "__main__":
    STANDALONE = True          # 直接跑本文件 = 自己就是那个麦克风进程
    start()
    print("mic bridge listening on %d" % PORT, flush=True)
    while True:
        time.sleep(1)
