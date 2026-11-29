# -*- coding: utf-8 -*-
"""AgentDash S3 授权内核（零第三方依赖，只用标准库）。

设计口径（2026-11-08 拍板）：
  · Free = 完整看板；Pro = 一次性买断，解锁 mic / camera / tts / spirit-pet。
    2026-11-08 追加：TTS 语音播报与灵宠同样归 Pro，不二次收费；AI token 永远用户自理。
  · APK 端**不放任何授权逻辑、不放购买入口**；授权只在电脑端。
  · 激活码自带 Ed25519 签名，签的内容至少覆盖：设备指纹 + 权益 + 签发时间。
    本机只带公钥验签，私钥绝不在包 / 仓库 / 外发文件里。
  · 一次性在线激活 → 之后永久离线可用；5 天本地试用；1 台设备绑定；
    每月 2 次换绑；无账号注册。
  · entitlements 用位掩码，ENTITLEMENTS 顺序一旦发布就只追加不重排，保证向前兼容。

产品口径说明（诚实边界）：
  官网「付款 → 自动发码」服务尚未上线，所以 ACTIVATION_URL 目前是 None，
  /api/license/activate 用本机端点做一次性校验的占位。接口形状已经按未来的
  在线服务定好：把 ACTIVATION_URL 填上即可切换成强制在线，调用方一行都不用改。
  本地授权文件不是防破解机制——目标是给诚实用户清晰的合规提示，不做反调试、不做
  内存完整性自校验；能改本机文件的人本来就能改代码。
  v0.35 起试用起点另存两处外部锚点（HKCU\\Software\\AgentDash 与
  %LOCALAPPDATA%\\AgentDash\\install.json），只是为了挡掉「删掉程序目录里两个 json
  就重置 5 天试用」这种零成本操作；三处都删掉仍然能重置，这是已知且接受的边界。

文件位置：
  license_state.json / device_id.json 跟本模块同目录（dashboard/），属于运行态，
  .gitignore 已排除，package_pc.py 的 IGNORE 也会排除，绝不带进分发包。
  外部锚点只存一个时间戳，不存指纹、不存机器信息。
"""

import base64
import hashlib
import json
import os
import platform
import re
import secrets
import struct
import subprocess
import sys
import threading
import time

import ed25519_pure

# ---- 常量 -----------------------------------------------------------------
# 本地旧钥（v0.28 自用 / 测试码用）。保留它，是为了让已经用旧码激活的机器
# 不失效；签它的私钥在 E:/Projects/_keys/agentdash_s3/private.key（仓库外）。
PUBLIC_KEY_HEX = "1D39456AABE16F9215CBE02E67FD0121B9AA2CD839778A134282A8E48D723B53"

# v0.30 线上发码服务（Worker agentdash-license / license.aivaultpro.com）的公钥，
# 由 GET /api/license/public-key 实测得到。线上签发的码用这把验。私钥只在
# Morty 侧的 Worker secret 里，绝不进 WB 的仓库 / 分发包。
SERVER_PUBLIC_KEY_HEX = "CA0DEAD2F0CD10EBE9ECCF4D12B5EF3F22DB412A394816DF3E538E61A938A343"

# 验签同时信任两把：线上码（服务器钥）与旧本地码都能过。包里只有公钥，无私钥。
PUBLIC_KEYS_HEX = (SERVER_PUBLIC_KEY_HEX, PUBLIC_KEY_HEX)

# v0.30：官网发码服务已上线，激活 / 换绑走在线校验；留空即退回纯本地占位。
ACTIVATION_URL = "https://license.aivaultpro.com"

# v1.01：付款页（Stripe Payment Link）。电脑看板、手机端引导、托盘菜单三处共用这一份，
# 别在各处再写一遍字面量 —— 改价格只改这里。带 client_reference_id=设备码，
# 方便付款记录和这台机器对上号（不是鉴权，纯对账用）。
BUY_URL = "https://buy.stripe.com/3cI9AU1KV1H22qB3zk2kw00"


def buy_url(fp=None):
    """带设备码的付款页地址。设备码拿不到就退回裸链接，不让流程断掉。"""
    from urllib.parse import quote
    try:
        fp = fp or fingerprint()
    except Exception:
        fp = ""
    return BUY_URL + ("?client_reference_id=" + quote(str(fp)) if fp else "")

ENTITLEMENTS = ("mic", "camera", "tts", "spirit-pet")   # 只追加，不重排
# v1.06：用户拍板试用期 3 天 → 5 天（Morty 2026-11-23 单内确认）。
# 收费模式、Pro 四项权益、锚点/到期逻辑一律不变，只改这一个时长常量；
# UI 的「剩余 N 天 M 小时」由 trial_left_s 现算，跟着这里自动变 5。
TRIAL_SECONDS = 120 * 3600
MAX_REBINDS = 2
REBIND_WINDOW = "calendar_month"        # 自然月（本地时区），到期自动清零

CODE_MAGIC = "AD3"
SIG_DOMAIN = b"AgentDash-S3-v1\n"       # 域分隔，别和别的签名串味
BODY_FMT = ">B16sHI6sB"                 # ver, fp(16B), ent(u16), iat(u32), cid(6B), rebinds(u8)
BODY_LEN = struct.calcsize(BODY_FMT)    # 30
SIG_LEN = 64
BLOB_LEN = SIG_LEN + BODY_LEN           # 94
B32_CHARS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # Crockford，去掉 I L O U
B32_LEN = (BLOB_LEN * 8 + 4) // 5       # 151
_B64U_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=")

STATE_DIR = os.path.dirname(os.path.abspath(__file__))
_PUBLIC_KEY = bytes.fromhex(PUBLIC_KEY_HEX)                    # 本地旧钥（sign_code 用）
_SERVER_KEY = bytes.fromhex(SERVER_PUBLIC_KEY_HEX)             # 线上发码服务钥
_PUBLIC_KEYS = [bytes.fromhex(k) for k in PUBLIC_KEYS_HEX]     # 验签信任集合（线上 + 本地）
_ALLOW_CACHE = {"ts": 0.0, "map": {}}
_FP_CACHE = ""


class LicenseError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code
        self.msg = msg or code


def _state_path():
    return os.path.join(STATE_DIR, "license_state.json")


def _device_path():
    return os.path.join(STATE_DIR, "device_id.json")


# ---- v0.35：试用起点锚点（防「删两个文件就重置 72 小时」） -------------------
# 状态文件就在程序目录里，用户删掉它俩就能重新起算试用。这里把「首次运行时间」
# 再写到程序目录**之外**的两处，读取时几处一起取**最早**值，删一处两处都白搭。
# 诚实边界：用户是管理员，把三处都翻出来删掉仍能重置；锚点只是把门槛从
# 「删两个文件」抬到「找三个隐藏位置」，不做反调试、不做内存自校验。
# 锚点里只存一个时间戳，不存指纹、不存机器信息，删掉程序也不影响系统。
ANCHOR_REG_PATH = r"Software\AgentDash"
ANCHOR_REG_NAME = "first_seen"
ANCHOR_SUBDIR = "AgentDash"
ANCHOR_FILE = "install.json"
_ANCHOR_CACHE = {"ts": 0, "ready": False}      # 进程内缓存，避免每次轮询都读注册表


def _anchor_local_path():
    """%LOCALAPPDATA%\\AgentDash\\install.json；非 Windows 退回 XDG_DATA_HOME。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or ""
    if not base:
        return None
    return os.path.join(base, ANCHOR_SUBDIR, ANCHOR_FILE)


def _anchor_read():
    """读外部锚点，返回合理的时间戳列表（读不到就当没有，绝不抛）。"""
    out = []
    if sys.platform.startswith("win"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ANCHOR_REG_PATH,
                                0, winreg.KEY_READ) as k:
                v = int(winreg.QueryValueEx(k, ANCHOR_REG_NAME)[0] or 0)
            if v > 0:
                out.append(v)
        except Exception:
            pass
    p = _anchor_local_path()
    if p:
        try:
            with open(p, "r", encoding="utf-8") as f:
                v = int((json.load(f) or {}).get("first_seen") or 0)
            if v > 0:
                out.append(v)
        except Exception:
            pass
    return out


def _anchor_ts():
    """锚点里最早的时间戳；0 表示一个都没有。"""
    if not _ANCHOR_CACHE["ready"]:
        vals = _anchor_read()
        _ANCHOR_CACHE["ts"] = min(vals) if vals else 0
        _ANCHOR_CACHE["ready"] = True
    return _ANCHOR_CACHE["ts"]


def _anchor_write(ts):
    """把首次运行时间落到两处锚点。已存在更早的值时只收紧、不放宽。"""
    ts = int(ts)
    if ts <= 0:
        return
    cur = _anchor_ts()
    if cur and cur <= ts:
        return
    if sys.platform.startswith("win"):
        try:
            import winreg
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, ANCHOR_REG_PATH,
                                    0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, ANCHOR_REG_NAME, 0, winreg.REG_SZ, str(ts))
        except Exception:
            pass                      # 写不了注册表就只靠文件锚点，绝不因此报错
    p = _anchor_local_path()
    if p:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"first_seen": ts, "v": 1}, f)
            os.replace(tmp, p)
        except Exception:
            pass
    _ANCHOR_CACHE["ts"] = ts
    _ANCHOR_CACHE["ready"] = True



# ---- Crockford Base32：大小写不敏感、忽略分隔符、粘贴友好 -------------------
def _b32e(data):
    bits = n = 0
    out = []
    for b in data:
        bits = (bits << 8) | b
        n += 8
        while n >= 5:
            n -= 5
            out.append(B32_CHARS[(bits >> n) & 31])
            bits &= (1 << n) - 1
    if n:
        out.append(B32_CHARS[(bits << (5 - n)) & 31])
    return "".join(out)


def _b32d(s):
    bits = n = 0
    out = bytearray()
    for ch in s:
        v = B32_CHARS.find(ch)
        if v < 0:
            raise LicenseError("bad_code", "激活码含非法字符")
        bits = (bits << 5) | v
        n += 5
        if n >= 8:
            n -= 8
            out.append((bits >> n) & 0xFF)
            bits &= (1 << n) - 1
    if n and bits:                       # 尾部补位必须是 0，否则算被改过
        raise LicenseError("bad_code", "激活码尾部不合法")
    return bytes(out)


def normalize_code(code):
    """把用户粘贴的码规整成纯 Base32 串：去分隔符、大小写、易混淆字符。"""
    if not isinstance(code, str):
        raise LicenseError("bad_code", "激活码格式不对")
    s = re.sub(r"[\s\-_./]", "", code.strip().upper())
    # 只有当长度正好等于「前缀 + 定长正文」时才剥前缀。
    # 不能见 AD3 就剥：正文头三个字符碰巧是 AD3 的概率约 1/32768。
    if s.startswith(CODE_MAGIC) and len(s) == B32_LEN + len(CODE_MAGIC):
        s = s[len(CODE_MAGIC):]
    s = s.replace("O", "0").replace("I", "1").replace("L", "1")
    if "U" in s:                        # Crockford 明确排除 U，不做猜测映射
        raise LicenseError("bad_code", "激活码含非法字符 U")
    if len(s) != B32_LEN or any(c not in B32_CHARS for c in s):
        raise LicenseError("bad_code", "激活码长度或字符不对")
    return s


def format_code(blob):
    raw = _b32e(blob)
    return CODE_MAGIC + "-" + "-".join(raw[i:i + 8] for i in range(0, len(raw), 8))


def parse_code(code):
    """→ (sig[64], body[30])；不改签名就开始验，长度不对直接拒。"""
    blob = _b32d(normalize_code(code))
    if len(blob) != BLOB_LEN:
        raise LicenseError("bad_code", "激活码长度不对")
    return blob[:SIG_LEN], blob[SIG_LEN:]


def build_body(fp_hex, ent=None, iat=None, cid=None, rb=MAX_REBINDS):
    """签发侧用：把设备指纹 / 权益 / 签发时间 / 码编号 / 换绑额度打包成 30 字节。"""
    fp_hex = str(fp_hex or "").replace("-", "").strip().upper()
    if len(fp_hex) != 32 or any(c not in "0123456789ABCDEF" for c in fp_hex):
        raise LicenseError("bad_fp", "设备码必须是 32 位十六进制")
    mask = 0
    for name in (ent if ent is not None else ENTITLEMENTS):
        if name not in ENTITLEMENTS:
            raise LicenseError("bad_ent", "未知权益 " + str(name))
        mask |= 1 << ENTITLEMENTS.index(name)
    if mask >= 1 << 16:
        raise LicenseError("bad_ent", "权益位掩码溢出")
    c = cid if isinstance(cid, bytes) else secrets.token_bytes(6)
    if len(c) != 6:
        raise LicenseError("bad_cid", "码编号必须是 6 字节")
    return struct.pack(BODY_FMT, 1, bytes.fromhex(fp_hex), mask,
                       int(iat if iat is not None else time.time()), c, int(rb))


def decode_body(body):
    if len(body) != BODY_LEN:
        raise LicenseError("bad_code", "激活码正文长度不对")
    ver, fp, mask, iat, cid, rb = struct.unpack(BODY_FMT, body)
    if ver != 1:
        raise LicenseError("bad_ver", "不支持的激活码版本")
    if mask >> len(ENTITLEMENTS):
        raise LicenseError("bad_ent", "激活码含未知权益位")
    return {
        "ver": ver,
        "fp": fp.hex().upper(),
        "ent": [n for i, n in enumerate(ENTITLEMENTS) if mask & (1 << i)],
        "ent_mask": mask,
        "iat": iat,
        "cid": cid.hex().upper(),
        "rb": rb,
    }


def verify_code(code):
    """本机验签：公钥随包，私钥不在包里。任何异常都当无效码，绝不降级放行。
    v0.30：依次尝试「线上服务器钥」与「本地旧钥」，任一验过即可。"""
    sig, body = parse_code(code)
    if not any(ed25519_pure.verify(sig, SIG_DOMAIN + body, pk) for pk in _PUBLIC_KEYS):
        raise LicenseError("bad_sig", "签名校验失败，激活码无效或被篡改")
    pay = decode_body(body)
    now = time.time()
    if pay["iat"] > now + 86400:
        raise LicenseError("bad_iat", "签发时间晚于本机时间")
    if pay["iat"] < 1500000000:         # 2017-07 之前，明显是伪造
        raise LicenseError("bad_iat", "签发时间不合法")
    return pay


def sign_code(body, private_seed):
    """签发侧用（tools/sign_license.py 调）。本函数不读磁盘、不找密钥，
    私钥由调用方从仓库外显式传入，包内不存在任何可自动加载的私钥路径。"""
    if len(body) != BODY_LEN:
        raise LicenseError("bad_body", "正文长度不对")
    sig = ed25519_pure.sign(SIG_DOMAIN + body, private_seed, _PUBLIC_KEY)
    return format_code(sig + body)


# ---- 线上发码服务签发的 license（v0.32）-----------------------------------
# 形状：`b64url(payload_json) + "." + b64url(sig64)`，**没有 header 段**，
# 签名覆盖 payload 的原始 JSON 字节（不是 base64 串、也不带域前缀）。
# payload = {v, license_id, device_fingerprint, entitlements[], issued_at}
# 与本地 AD3- 码是两套格式：AD3- 是 94 字节定长正文，这个是变长 JSON。
def _b64u_dec(s):
    s = str(s or "").strip()
    if not s or any(c not in _B64U_CHARS for c in s):
        raise LicenseError("bad_code", "激活码含非法字符")
    pad = "=" * (-len(s) % 4)
    try:
        return base64.urlsafe_b64decode(s + pad)
    except Exception:
        raise LicenseError("bad_code", "激活码无法解码")


def parse_server_license(tok):
    """验服务器签发的 license，返回与 decode_body 同形状的 claims。"""
    s = str(tok or "").strip()
    if s.count(".") != 1:
        raise LicenseError("bad_code", "激活码格式不对")
    p64, s64 = s.split(".")
    payload = _b64u_dec(p64)
    sig = _b64u_dec(s64)
    if len(sig) != SIG_LEN:
        raise LicenseError("bad_code", "激活码签名长度不对")
    if not ed25519_pure.verify(sig, payload, _SERVER_KEY):
        raise LicenseError("bad_sig", "签名校验失败，激活码无效或被篡改")
    try:
        j = json.loads(payload.decode("utf-8"))
    except Exception:
        raise LicenseError("bad_code", "激活码内容无法解析")
    if not isinstance(j, dict) or j.get("v") != 1:
        raise LicenseError("bad_ver", "不支持的激活码版本")
    fp = str(j.get("device_fingerprint") or "").strip().upper()
    if len(fp) != 32 or any(c not in "0123456789ABCDEF" for c in fp):
        raise LicenseError("bad_fp", "激活码里的设备码不合法")
    ent = [e for e in (j.get("entitlements") or []) if e in ENTITLEMENTS]
    if not ent:
        raise LicenseError("bad_ent", "激活码没有可用权益")
    iat = int(j.get("issued_at") or 0)
    now = time.time()
    if iat > now + 86400:
        raise LicenseError("bad_iat", "签发时间晚于本机时间")
    if iat < 1500000000:
        raise LicenseError("bad_iat", "签发时间不合法")
    lid = str(j.get("license_id") or "")
    return {
        "ver": 1,
        "fp": fp,
        "ent": ent,
        "ent_mask": sum(1 << ENTITLEMENTS.index(e) for e in ent),
        "iat": iat,
        # 服务器用 uuid 当码编号，本地档只存 12 位十六进制便于显示
        "cid": re.sub(r"[^0-9A-F]", "", lid.upper())[:12] or "000000000000",
        "rb": MAX_REBINDS,
        "license_id": lid,
    }


def detect_kind(code):
    """区分三种串：ad3（本地签名码）/ license（服务器签发）/ voucher（付款兑换凭证）。"""
    s = str(code or "").strip()
    if not s:
        return "empty"
    if s.count(".") == 1 and all(c in _B64U_CHARS for c in s.replace(".", "")):
        return "license"
    if re.sub(r"[\s\-_./]", "", s.upper()).startswith(CODE_MAGIC):
        return "ad3"
    return "voucher"


def verify_any(code):
    """按格式分派验签。voucher 是兑换凭证、不能本地验，必须走在线兑换。"""
    kind = detect_kind(code)
    if kind == "ad3":
        return verify_code(code)
    if kind == "license":
        return parse_server_license(code)
    if kind == "empty":
        raise LicenseError("empty", "没有填激活码")
    raise LicenseError("voucher", "这是兑换凭证，需要联网兑换一次")


# ---- 设备指纹 -------------------------------------------------------------
# 取这几项都是「换主板 / 重装系统才会变」的稳定 ID，不含用户名、MAC、IP：
#   1) HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid  （必选，快、一定有）
#   2) Win32_ComputerSystemProduct.UUID  （SMBIOS 系统 UUID）
#   3) Win32_BaseBoard.SerialNumber      （主板序列）
#   4) Win32_BIOS.SerialNumber           （BIOS 序列）
#   5) Win32_Processor.ProcessorId       （CPU ID）
# 全部规范化（去空白、转大写、丢掉 O.E.M. 占位串）后排序拼接，取 SHA-256 前 16
# 字节 = 32 位十六进制。首次算完写 device_id.json 缓存，以后不再跑 PowerShell，
# 也不会因为某次 CIM 查询失败就改变指纹导致已激活的码突然失效。
_BAD_IDS = ("", "NONE", "N/A", "UNKNOWN", "0", "NOTAPPLICABLE",
            "SYSTEMSERIALNUMBER", "DEFAULTSTRING", "123456789",
            "00000000-0000-0000-0000-000000000000",
            "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF")


def _norm_id(v):
    v = re.sub(r"\s+", "", str(v or "").strip().upper())
    if not v or v in _BAD_IDS:
        return ""
    for bad in ("TOBEFILLED", "DEFAULTSTRING", "NOTAPPLICABLE", "NONE"):
        if bad in v:
            return ""
    if set(v) <= {"0"} or set(v) <= {"F"}:
        return ""
    return v


def _collect_ids():
    ids = []
    try:
        import winreg
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography", 0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            v = _norm_id(winreg.QueryValueEx(k, "MachineGuid")[0])
            if v:
                ids.append("MG:" + v)
    except Exception:
        pass
    # 一次 PowerShell 拿齐 4 项 CIM 属性；失败 / 超时就只用 MachineGuid。
    try:
        ps = ("$ErrorActionPreference='SilentlyContinue';"
              "$c=Get-CimInstance Win32_ComputerSystemProduct;"
              "$b=Get-CimInstance Win32_BaseBoard;"
              "$s=Get-CimInstance Win32_BIOS;"
              "$p=Get-CimInstance Win32_Processor | Select-Object -First 1;"
              "Write-Output ('UUID='+$c.UUID);Write-Output ('BOARD='+$b.SerialNumber);"
              "Write-Output ('BIOS='+$s.SerialNumber);Write-Output ('CPU='+$p.ProcessorId)")
        out = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=8, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0)
        for line in out.decode("utf-8", "ignore").splitlines():
            key, _, val = line.partition("=")
            v = _norm_id(val)
            if v and key.strip() in ("UUID", "BOARD", "BIOS", "CPU"):
                ids.append(key.strip() + ":" + v)
    except Exception:
        pass
    if not ids:
        ids = ["FALLBACK:" + _norm_id(platform.node() + "|" + os.path.expanduser("~"))]
    return sorted(set(ids))


def fingerprint():
    """32 位大写十六进制设备码，可以在设置页复制给发码人。"""
    global _FP_CACHE
    if _FP_CACHE:
        return _FP_CACHE
    try:
        with open(_device_path(), "r", encoding="utf-8") as f:
            cached = (json.load(f) or {}).get("fp", "")
        if len(cached) == 32:
            _FP_CACHE = cached
            return cached
    except Exception:
        pass
    ids = _collect_ids()
    fp = hashlib.sha256("\n".join(ids).encode("utf-8")).digest()[:16].hex().upper()
    try:
        _write_json(_device_path(), {"fp": fp, "parts": len(ids),
                                     "ts": int(time.time())})
    except Exception:
        pass
    _FP_CACHE = fp
    return fp


# ---- 本地状态机 -----------------------------------------------------------
def _sweep_orphan_tmp(path):
    """清掉被强杀留下的写盘残留（`<path>.<pid>.<tid>.tmp`）。

    正常路径 os.replace 之后 tmp 就不在了；但进程在 open 与 replace 之间被杀
    （看门狗重启、任务管理器结束进程）就会留下 538 字节的状态副本 —— 里面有
    完整激活码。v0.31 发现它们被打进了分发包，所以这里做一次兜底清扫。
    只清 1 小时前的：正在写的那份只有几秒，不会被误删。
    """
    d = os.path.dirname(path) or "."
    base = os.path.basename(path)
    now = time.time()
    try:
        for fn in os.listdir(d):
            if not (fn.startswith(base + ".") and fn.endswith(".tmp")):
                continue
            p = os.path.join(d, fn)
            try:
                if now - os.path.getmtime(p) > 3600:
                    os.remove(p)
            except Exception:
                pass
    except Exception:
        pass


def _write_json(path, obj):
    # server / mic_worker / tray 三个进程可能同时写：tmp 名字必须带 pid+线程号，
    # 否则两个进程会互相把对方写了一半的 tmp 覆盖掉。os.replace 本身是原子的。
    _sweep_orphan_tmp(path)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    try:
        os.replace(tmp, path)
    except Exception:
        # 替换失败就把自己的 tmp 收掉，别留一份带激活码的副本在磁盘上。
        try:
            os.remove(tmp)
        except Exception:
            pass
        raise
    # 再留一份 .bak：万一某次写盘被打断，还能从备份恢复，不至于把已激活
    # 的用户误判成「重新开始 5 天试用」。
    try:
        bak = tmp + ".bak"
        with open(bak, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(bak, path + ".bak")
    except Exception:
        pass


def _load_state():
    d = {}
    for p in (_state_path(), _state_path() + ".bak"):
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and d:
                break
        except Exception:
            continue
    if not isinstance(d, dict):
        d = {}
    raw_now = time.time()
    seen = float(d.get("last_seen") or 0)
    # 把系统时间往回拨不能延长试用：有效时间取「本机时钟」与「见过的最晚时间」的较大者。
    # 但被手工写成遥远未来的 last_seen 视为篡改，直接拉回当前。
    now = max(raw_now, seen) if seen <= raw_now + 86400 else raw_now

    # v0.35：状态文件 + 外部锚点一起取**最早**的合理时间。
    # 只看状态文件的话，删掉 license_state.json 和 .bak 就重新起算 5 天；
    # 有了锚点，删文件读到的是注册表 / %LOCALAPPDATA% 里那份原始时间。
    cands = []
    ts_file = float(d.get("trial_start") or 0)
    if 0 < ts_file <= now + 86400:
        cands.append(ts_file)
    a = float(_anchor_ts() or 0)
    if 0 < a <= now + 86400:
        cands.append(a)
    ts = min(cands) if cands else 0.0
    if not ts:                       # 没起过试用、也没有锚点 → 从此刻起算
        ts = now

    if int(ts) != int(d.get("trial_start") or 0):
        d["trial_start"] = int(ts)
        d["last_seen"] = int(now)
        _write_json(_state_path(), d)
    elif now - seen >= 60:
        d["last_seen"] = int(now)
        _write_json(_state_path(), d)
    _anchor_write(int(ts))           # 首次补齐锚点；只收紧不放宽
    d.setdefault("v", 1)
    return d, now


def status():
    """给设置页 / 接口用的完整授权状态。只读，不产生副作用（除首次建试用档）。"""
    d, now = _load_state()
    fp = fingerprint()
    lic = d.get("license") if isinstance(d.get("license"), dict) else None
    pay = None
    bound_fp = ""
    activated_at = 0
    if lic and lic.get("code") and lic.get("bound_fp") == fp:
        if lic.get("kind") == "voucher":
            # v1.09：兑换码激活 —— 码本身不带签名， legitimacy 由「哈希在已签清单里
            # 且本机记录已兑」担保（voucher_core 验签清单 + 查 used）。
            # 权益与付款激活完全一致：这里造一个等价 claims 交给同一段状态机。
            try:
                import voucher_core
                v = d.get("voucher") if isinstance(d.get("voucher"), dict) else {}
                h = str(lic.get("code", ""))[len("VOUCHER-"):]
                signed = voucher_core._verified_hashes()
                if h in signed and h in v.get("used", []) and h not in v.get("revoked", []):
                    pay = {"ent": tuple(ENTITLEMENTS), "iat": int(lic.get("issued_at") or 0),
                           "cid": "VOUCHER", "fp": fp}
                    bound_fp = fp
                    activated_at = int(lic.get("activated_at") or 0)
            except Exception:
                pay = None
        else:
            try:
                pay = verify_any(lic["code"])
                bound_fp = fp
                activated_at = int(lic.get("activated_at") or 0)
            except LicenseError:
                pay = None
    trial_left = max(0.0, TRIAL_SECONDS - (now - float(d["trial_start"])))
    trial_on = trial_left > 0
    if pay:
        effective = list(pay["ent"])
        state = "activated"
    elif trial_on:
        effective = list(ENTITLEMENTS)
        state = "trial"
    else:
        effective = []
        state = "expired"
    rb = d.get("rebind") if isinstance(d.get("rebind"), dict) else {}
    month = time.strftime("%Y-%m", time.localtime(now))
    used = int(rb.get("count") or 0) if rb.get("month") == month else 0
    return {
        "state": state,
        "pro": bool(effective),
        "effective": effective,
        "entitlements": list(ENTITLEMENTS),
        "fp": fp,
        "bound_fp": bound_fp or (lic or {}).get("bound_fp", ""),
        "bound_this_device": bool(pay),
        "activated_at": activated_at,
        "code_cid": pay["cid"] if pay else "",
        "code_iat": pay["iat"] if pay else 0,
        "trial_start": int(d["trial_start"]),
        "trial_left_s": int(trial_left),
        "trial_left_h": round(trial_left / 3600.0, 1),
        "trial_seconds": TRIAL_SECONDS,
        "rebind_month": month,
        "rebind_used": used,
        "rebind_left": max(0, MAX_REBINDS - used),
        "rebind_max": MAX_REBINDS,
        "rebind_window": REBIND_WINDOW,
        "online_mode": "online" if ACTIVATION_URL else "local",
        "activation_url": ACTIVATION_URL or "",
        "public_key": PUBLIC_KEY_HEX,
        "public_keys": list(PUBLIC_KEYS_HEX),
    }


def public_status():
    """塞进 /api/stats 的精简版：不暴露设备码 / 公钥 / 码编号。"""
    s = status()
    return {"state": s["state"], "pro": s["pro"],
            "trial_left_h": s["trial_left_h"],
            "rebind_left": s["rebind_left"]}


def allowed(name, ttl=10):
    """门控入口。非 Pro 功能一律放行；Pro 权益结果缓存 10 秒，
    免得音频 / 视频每帧都去读盘 + 验一次签。"""
    if name not in ENTITLEMENTS:
        return True
    now = time.time()
    if now - _ALLOW_CACHE["ts"] > ttl or not _ALLOW_CACHE["map"]:
        eff = status()["effective"]
        _ALLOW_CACHE["map"] = {e: (e in eff) for e in ENTITLEMENTS}
        _ALLOW_CACHE["ts"] = now
    return bool(_ALLOW_CACHE["map"].get(name, False))


def invalidate_cache():
    _ALLOW_CACHE["ts"] = 0.0


# Cloudflare 会按 UA 拦脚本请求（默认 urllib UA 直接 403/1010），统一带浏览器 UA。
_HTTP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _online_post(url, payload, timeout=10):
    """POST JSON 到发码服务；把 4xx/5xx 的 {error} 也解析出来，不吞错误码。"""
    import urllib.request
    import urllib.error
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": _HTTP_UA,
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode("utf-8", "ignore") or "{}")
        return True, j
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8", "ignore") or "{}")
        except Exception:
            j = {}
        return False, j or {"error": "http_%d" % e.code}
    except Exception as e:
        return False, {"error": str(e)}


def online_redeem(code, fp, rebind=False):
    """一次性在线校验（v0.30，已接 license.aivaultpro.com）。

    普通激活 → POST /api/license/redeem {token, device_fingerprint}
    换绑     → POST /api/license/rebind {license, new_device_fingerprint}
    服务端做「一码一机 / 已用码 / 黑名单 / 每月换绑 2 次」判定；失败就不给激活。
    返回 ok=False 时带 error（invalid_token / already_bound / quota_exceeded / 网络错误）。
    """
    if not ACTIVATION_URL:
        return {"ok": True, "mode": "local", "note": "issuing-service-not-connected"}
    base = ACTIVATION_URL.rstrip("/")
    if rebind:
        ok, j = _online_post(base + "/api/license/rebind",
                             {"license": code, "new_device_fingerprint": fp})
    else:
        ok, j = _online_post(base + "/api/license/redeem",
                             {"token": code, "device_fingerprint": fp})
    good = ok and (bool(j.get("ok")) or ("error" not in j))
    return {"ok": good, "mode": "online",
            "error": ("" if good else (j.get("error") or "online_failed")),
            "raw": j}


def by_session(session_id):
    """付款成功页用：按 Stripe session_id 取已签发的码。未付款时 status=pending。
    v0.32：状态值是 pending / unpaid / ready（不是 issued）；ready 时带 token，
    这个 token 是兑换凭证（24 字节随机串），不是 AD3- 码。"""
    if not ACTIVATION_URL:
        return {"status": "disabled"}
    import urllib.request
    import urllib.error
    from urllib.parse import quote
    url = ACTIVATION_URL.rstrip("/") + "/api/license/by-session?session_id=" + quote(str(session_id))
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": _HTTP_UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", "ignore") or "{}")
    except Exception as e:
        return {"status": "error", "error": str(e)}


def redeem_voucher(token, fp=None):
    """付款凭证 → 服务器签发的 license（v0.32）。

    凭证不能本地验签（它是随机串，不是签名体），只能 POST /api/license/redeem
    换回 `{license: "b64u(payload).b64u(sig)"}`。换回来的 license 再由
    parse_server_license 验签 + 比对设备指纹。
    """
    fp = fp or fingerprint()
    r = online_redeem(token, fp, rebind=False)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "online_failed", "raw": r.get("raw")}
    raw = r.get("raw") or {}
    lic = raw.get("license") or raw.get("code") or ""
    if not lic:
        return {"ok": False, "error": "no_license", "raw": raw}
    return {"ok": True, "license": str(lic).strip(), "raw": raw}


def activate(code, rebind=False, online_ok=False, claims=None):
    """把验证过的码写进本地授权档。换绑必须 online_ok（由在线端点给）。

    「换绑次数写进 license」：state.license.rebind_count + state.rebind.count/history
    同时落盘；签名后的码本身不可变，可变计数属于本地授权记录。

    v0.32：三种串都收 —— AD3- 本地码（存规范化展示码）、服务器 license（原样存）、
    以及由调用方先换成 license 的兑换凭证。claims 可传入避免重复验签。
    """
    kind = detect_kind(code)
    pay = claims or verify_any(code)
    fp = fingerprint()
    if not online_ok:
        raise LicenseError("offline", "激活需要在线校验一次")
    d, now = _load_state()
    month = time.strftime("%Y-%m", time.localtime(now))
    rb = d.get("rebind") if isinstance(d.get("rebind"), dict) else {}
    if rb.get("month") != month:
        rb = {"month": month, "count": 0, "history": []}
    rb.setdefault("count", 0)
    rb.setdefault("history", [])
    if pay["fp"] != fp:
        if not rebind:
            raise LicenseError("fp_mismatch", "此激活码绑定的是另一台设备")
        if int(rb["count"]) >= MAX_REBINDS:
            raise LicenseError("quota", "本月换绑次数已用完（每月 %d 次）" % MAX_REBINDS)
        rb["count"] = int(rb["count"]) + 1
        rb["history"].append(int(now))
    # AD3- 存规范化的展示码（带前缀与分组），解析时两种写法都认；
    # 服务器 license 原样存，它自己就是签名体，不能改写。
    if kind == "ad3":
        sig, body = parse_code(code)
        stored = format_code(sig + body)
    else:
        stored = str(code).strip()
    d["license"] = {
        "code": stored,
        "bound_fp": fp,
        "activated_at": int(now),
        "issued_at": pay["iat"],
        "code_cid": pay["cid"],
        "rebind_count": int(rb["count"]),
    }
    d["rebind"] = rb
    _write_json(_state_path(), d)
    invalidate_cache()
    return status()


if __name__ == "__main__":
    print(json.dumps(status(), ensure_ascii=False, indent=2))
