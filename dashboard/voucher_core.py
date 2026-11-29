# -*- coding: utf-8 -*-
"""v1.09 兑换码核心：离线签名清单 + 本地激活（权益与付款激活完全一致）。

安全模型：
  - 进包的只有「码哈希清单 + 签名 + 公钥」，没有明文码、没有生成算法。
  - 启动时先验清单签名（Ed25519），签名不对 → 整个清单拒收（防篡改）。
  - 用户贴码 → 规范化 → SHA-256 → 在已签清单里查；查不到就是假码。
  - 私钥永远不进包 / 仓库 / 附件，只在发码方离线保管。

状态（写在 license_state.json 的 voucher 段，随本机授权档一起备份/卸载清理）：
  used:      已兑码哈希列表（本机记录，防同码二次用；不存明文）
  fails:     连续错码次数
  lock_until: 锁定到期的 unix 秒
  reported:  已上报服务端的码哈希（联网时）
  revoked:   服务端下发的吊销码哈希

对外接口：
  check_manifold()          -> (ok, reason) 清单+签名自检（打包期/启动期）
  redeem(code)              -> {"ok":bool, "code":err, "msg":...}  兑换并激活
  status()                  -> 兑换系统状态（诊断用，绝不返回明文码）
  report_used()             -> 联网上报已兑哈希 + 拉取吊销清单（失败静默）
"""
import datetime
import hashlib
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ed25519_pure  # noqa: E402

MANIFEST = os.path.join(HERE, "voucher_manifest.json")
PUBKEY = os.path.join(HERE, "voucher_pubkey.json")
SIG_DOMAIN = b"AgentDash-Voucher-v1\n"

# 码格式：AGENTDASH-XXXX-XXXX-XXXX，字符集去掉 0/O、1/I/L
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_GRP = "[%s]{4}" % _ALPHABET
_CODE_RE = re.compile(r"^AGENTDASH-%s-%s-%s$" % (_GRP, _GRP, _GRP))
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")

# 防猜：错 5 次锁 60 秒，之后每次翻倍，封顶 24 小时
MAX_FAILS = 5
LOCK_BASE = 60
LOCK_MAX = 24 * 3600

_CACHE = {"ts": 0.0, "hashes": None}
_CACHE_TTL = 30.0

# v1.09 服务端契约（Morty 定，Worker + D1，host aivaultpro.com/api/agentdash/）
# POST /redeemed  上报已兑码哈希    GET /revoked?since=  拉吊销清单
# 两条都无鉴权头；延迟验证铁律：激活永远不联网等，同步只在后台跑。
_API_BASE = os.environ.get("AGENTDASH_VOUCHER_API", "https://aivaultpro.com/api/agentdash").rstrip("/")
REPORT_URL = _API_BASE + "/redeemed"
REVOKE_URL = _API_BASE + "/revoked"
SYNC_INTERVAL = 3600          # 每小时最多一次（契约要求）
_BG = {"started": False, "lock": threading.Lock()}

_HTTP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


class VoucherError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def canonical(hashes):
    return SIG_DOMAIN + json.dumps({"v": 1, "hashes": sorted(hashes)},
                                   sort_keys=True, separators=(",", ":")).encode("utf-8")


def _verified_hashes(force=False):
    """读清单+公钥、验签、返回已签哈希集合。签名错就当整个清单不存在。"""
    now = time.time()
    if not force and _CACHE["hashes"] is not None and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["hashes"]
    m = _load_json(MANIFEST)
    p = _load_json(PUBKEY)
    if not isinstance(m, dict) or not isinstance(p, dict):
        raise VoucherError("no_manifest", "兑换码清单缺失，请联系客服")
    hashes = m.get("hashes")
    if not isinstance(hashes, list) or not hashes:
        raise VoucherError("no_manifest", "兑换码清单为空，请联系客服")
    if any(not isinstance(h, str) or not _HASH_RE.match(h) for h in hashes):
        raise VoucherError("bad_manifest", "兑换码清单格式异常，拒绝认码")
    try:
        sig = bytes.fromhex(m.get("sig", ""))
        pub = bytes.fromhex(p["pub"])
    except Exception:
        raise VoucherError("bad_manifest", "兑换码清单签名异常，拒绝认码")
    if not ed25519_pure.verify(sig, canonical(hashes), pub):
        raise VoucherError("bad_manifest", "兑换码清单验签失败，已拒收（可能被篡改）")
    result = frozenset(hashes)
    _CACHE["hashes"] = result
    _CACHE["ts"] = now
    return result


def check_manifold():
    """清单自检：打包期与启动期调用，返回 (ok, reason)。"""
    try:
        _verified_hashes(force=True)
        return True, "ok"
    except VoucherError as e:
        return False, e.code
    except Exception:
        return False, "unknown"


def code_hash(code):
    return hashlib.sha256(str(code).strip().upper().encode("utf-8")).hexdigest()


def normalize(code):
    s = re.sub(r"[\s\-_]", "", str(code or "").strip().upper())
    if not s.startswith("AGENTDASH"):
        raise VoucherError("bad_code", "激活码格式不对，请检查是否复制完整")
    body = s[len("AGENTDASH"):]
    if len(body) != 12 or any(c not in _ALPHABET for c in body):
        raise VoucherError("bad_code", "激活码格式不对，请检查是否复制完整")
    return "AGENTDASH-" + "-".join(body[i:i + 4] for i in range(0, 12, 4))


def _state():
    import license_core
    d, now = license_core._load_state()
    v = d.get("voucher") if isinstance(d.get("voucher"), dict) else {}
    v.setdefault("used", [])
    v.setdefault("fails", 0)
    v.setdefault("lock_until", 0)
    v.setdefault("reported", [])
    v.setdefault("revoked", [])
    return license_core, d, v, now


def _save(license_core, d, v):
    d["voucher"] = v
    license_core._write_json(license_core._state_path(), d)


def status():
    """兑换系统只读状态（诊断/设置页用，不泄露任何明文码）。"""
    try:
        hashes = _verified_hashes()
        valid = len(hashes)
    except VoucherError:
        valid = 0
    try:
        _lc, _d, v, _now = _state()
        locked = int(v.get("lock_until") or 0)
        return {"valid_codes": valid, "used": len(v["used"]),
                "locked": locked > time.time(), "lock_left_s": max(0, int(locked - time.time())),
                "fails": int(v.get("fails") or 0), "reported": len(v["reported"]),
                "revoked": len(v["revoked"])}
    except Exception:
        return {"valid_codes": valid, "used": 0, "locked": False,
                "lock_left_s": 0, "fails": 0, "reported": 0, "revoked": 0}


def redeem(code):
    """兑换并激活 Pro。成功返回 {"ok":True,...}；失败带 code/msg。"""
    try:
        norm = normalize(code)
    except VoucherError as e:
        return {"ok": False, "code": e.code, "msg": e.msg}

    license_core, d, v, now = _state()

    # 锁定检查（锁定期间直接拒，不算新错码，防无限翻倍把用户锁死到第二天）
    locked = int(v.get("lock_until") or 0)
    if locked > now:
        left = int(locked - now)
        return {"ok": False, "code": "locked",
                "msg": "输错次数过多，请 %d 秒后再试" % left}

    h = code_hash(norm)
    try:
        signed = _verified_hashes()
    except VoucherError as e:
        return {"ok": False, "code": e.code, "msg": e.msg}

    # 真码判定：在已签清单里
    if h not in signed:
        fails = int(v.get("fails") or 0) + 1
        v["fails"] = fails
        if fails >= MAX_FAILS:
            # 第 5 次起锁 60s；若已有锁且已过期，翻倍（封顶 24h）
            prev = float(v.get("last_lock_seconds") or 0)
            secs = min(LOCK_MAX, LOCK_BASE * (2 ** max(0, int(fails) - MAX_FAILS)))
            if prev and secs <= prev:
                secs = min(LOCK_MAX, prev * 2)
            v["lock_until"] = int(now + secs)
            v["last_lock_seconds"] = secs
            v["fails"] = 0
            _save(license_core, d, v)
            return {"ok": False, "code": "locked",
                    "msg": "输错 %d 次，已锁定 %d 秒" % (MAX_FAILS, secs)}
        _save(license_core, d, v)
        return {"ok": False, "code": "bad_code",
                "msg": "激活码无效（还可尝试 %d 次）" % (MAX_FAILS - fails)}

    # 已用 / 已吊销
    if h in v["used"] or h in v["revoked"]:
        return {"ok": False, "code": "already_used",
                "msg": "这个激活码已经使用过了，请联系客服"}

    # 激活：走付款激活同一个 license_core.activate，权益完全一致。
    # 兑换码不是 AD3/服务器 license 那种自带签名的码，这里用 voucher 专用分支落盘。
    fp = license_core.fingerprint()
    v["used"].append(h)
    v["fails"] = 0
    v["lock_until"] = 0
    v["last_lock_seconds"] = 0
    _save(license_core, d, v)

    lic = {
        "code": "VOUCHER-" + h,   # 只存码哈希，绝不存明文码
        "kind": "voucher",
        "bound_fp": fp,
        "activated_at": int(now),
        "issued_at": int(now),
        "code_cid": "VOUCHER",
        "rebind_count": 0,
    }
    d["license"] = lic
    license_core._write_json(license_core._state_path(), d)
    license_core.invalidate_cache()
    st = license_core.status()
    return {"ok": True, "status": st, "kind": "voucher"}


def _post(url, payload, timeout=8):
    import urllib.request
    import urllib.error
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": _HTTP_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, json.loads(r.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as e:
        return False, {"error": "http_%d" % e.code}
    except Exception as e:
        return False, {"error": str(e)}


def _device_id():
    """契约要求「每台设备首次运行生成的稳定 UUID」。
    复用 license_core 的硬件指纹（稳定 32 hex），不另造一个易丢的 UUID。"""
    import license_core
    try:
        return license_core.fingerprint()
    except Exception:
        return ""


def _app_version():
    # 包根 VERSION（package_pc.py 由 tag 写出）；源码树没有就读 CHANGELOG 顶部。
    root = os.path.dirname(HERE)
    p = os.path.join(root, "VERSION")
    try:
        s = open(p, encoding="utf-8").read().strip()
        if s:
            return s if s.startswith("v") else "v" + s
    except Exception:
        pass
    return "v1.09"


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def report_used():
    """后台联网：逐条上报已兑码哈希 + 拉取吊销清单。失败静默，不影响激活。

    契约：POST /redeemed body {code_hash, pair_id, device_id, platform,
                               app_version, redeemed_at}
          GET /revoked?since=<unix> → {updated_at, revoked:[{code_hash,
                               revoked_at, reason}]}
    记账单位：pair_id 有按 pair，否则按 device_id（PC 端暂无 QR pair → null）。
    """
    license_core, d, v, _now = _state()
    dev = _device_id()
    ver = _app_version()
    out = {"ok": True, "reported": 0, "revoked": 0, "deactivated": 0}

    # 1) 上报未报的已兑码（一条一次，契约按条记账）
    for h in list(v["used"]):
        if h in v["reported"]:
            continue
        ok, j = _post(REPORT_URL, {
            "code_hash": h, "pair_id": None, "device_id": dev,
            "platform": "windows", "app_version": ver, "redeemed_at": _utc_now()})
        if ok and j.get("ok"):
            v["reported"].append(h)
            out["reported"] += 1
            if j.get("status") == "already_redeemed_elsewhere":
                # 服务端说别处已兑 → 下次同步吊销；这里先记账，不立刻断用户 Pro
                # （延迟验证铁律：本地已激活的不因一次网络回包就打断）
                v.setdefault("pending_revoke", [])
                if h not in v["pending_revoke"]:
                    v["pending_revoke"].append(h)
        else:
            out["ok"] = False
            out["error"] = (j.get("error") or "report_failed") if isinstance(j, dict) else "report_failed"
            break                      # 网络不通就别循环重试，后台下次再试

    # 2) 拉吊销清单（增量，since = 上次 updated_at 的 unix 秒）
    since = int(v.get("revoked_since") or 0)
    ok, j = _get(REVOKE_URL + "?since=%d" % since)
    if ok and isinstance(j.get("revoked"), list):
        fresh = []
        for item in j["revoked"]:
            h = item.get("code_hash", "") if isinstance(item, dict) else str(item)
            if _HASH_RE.match(h) and h not in v["revoked"]:
                fresh.append(h)
        v["revoked"] = sorted(set(v["revoked"]) | set(fresh))
        out["revoked"] = len(fresh)
        upd = j.get("updated_at")
        if isinstance(upd, (int, float)):
            v["revoked_since"] = int(upd)
        # 本地已激活的码被吊销 → 就地失效
        lic = d.get("license") if isinstance(d.get("license"), dict) else {}
        if str(lic.get("code", "")).startswith("VOUCHER-"):
            h_act = str(lic["code"])[len("VOUCHER-"):]
            if h_act in v["revoked"]:
                d.pop("license", None)
                out["deactivated"] = 1
    else:
        out["ok"] = False

    _save(license_core, d, v)
    if out["deactivated"]:
        license_core.invalidate_cache()
    return out


def _get(url, timeout=8):
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, headers={"User-Agent": _HTTP_UA,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, json.loads(r.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as e:
        return False, {"error": "http_%d" % e.code}
    except Exception as e:
        return False, {"error": str(e)}


def start_watcher():
    """后台定时同步：启动后 20 秒跑一次，之后每小时一次。
    延迟验证铁律：这一步完全不阻塞 redeem()/激活。"""
    with _BG["lock"]:
        if _BG["started"]:
            return
        _BG["started"] = True

    def loop():
        while True:
            time.sleep(20 if not _BG.get("first_done") else SYNC_INTERVAL)
            try:
                report_used()
            except Exception:
                pass                    # 后台任务永不外抛
            _BG["first_done"] = True

    t = threading.Thread(target=loop, name="voucher-sync", daemon=True)
    t.start()


if __name__ == "__main__":
    print(json.dumps(status(), ensure_ascii=False, indent=2))
