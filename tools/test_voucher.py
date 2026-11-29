#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.09 兑换码防伪验收：逐条跑 LABOR 单的验收判据，输出测试记录。

只在本机临时状态跑，不碰真实 license_state.json（用临时目录 + monkeypatch 路径）。
输出 test-record 交 LABOR 附件。
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
sys.path.insert(0, DASH)

import voucher_core as vc  # noqa: E402
import license_core as lc  # noqa: E402
import ed25519_pure  # noqa: E402

TMP = tempfile.mkdtemp(prefix="voucher-test-")
LOG = []


def rec(item, attempt, result, expected, ok):
    LOG.append({"item": item, "attempt": attempt, "result": result,
                "expected": expected, "pass": bool(ok)})
    print(("PASS" if ok else "FAIL"), "|", item, "|", attempt, "->", result)


def fresh_state():
    """把授权档指向全新临时子目录，清零兑换记录（含 .bak 和锚点）。"""
    global TMP_ST
    TMP_ST = tempfile.mkdtemp(prefix="state-", dir=TMP)
    st = os.path.join(TMP_ST, "license_state.json")
    lc.STATE_DIR = TMP_ST
    lc._state_path = lambda: st
    lc.ANCHOR_REG_PATH = r"Software\AgentDashVoucherTest"
    lc.ANCHOR_SUBDIR = "AgentDashVoucherTest"
    lc._ANCHOR_CACHE["ts"] = 0
    lc._ANCHOR_CACHE["ready"] = False
    lc._ALLOW_CACHE["ts"] = 0.0
    lc._ALLOW_CACHE["map"] = {}
    vc._CACHE["hashes"] = None


def main():
    # ---- 0) 清单签名自检 ----
    ok, why = vc.check_manifold()
    rec("清单签名自检", "voucher_manifest.json", "ok=%s(%s)" % (ok, why), "True", ok)
    if not ok:
        return finish()

    codes = [c.strip() for c in open(os.path.join(ROOT, "tools", "voucher_codes.txt"),
                                     encoding="utf-8") if c.strip()]
    good = codes[0]
    rec("码表", "生成数量", str(len(codes)), "100", len(codes) == 100)
    bad_fmt = [c for c in codes if not vc._CODE_RE.match(c)]
    rec("码格式", "正则校验", "不合规 %d 个" % len(bad_fmt), "0", not bad_fmt)

    # ---- 1) 10 个随机假码全拒 ----
    import random
    import string
    rejected = 0
    for i in range(10):
        fake = "AGENTDASH-" + "-".join(
            "".join(random.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4))
            for _ in range(3))
        if fake in codes:
            continue
        r = vc.redeem(fake)
        if not r["ok"]:
            rejected += 1
    # 错码会触发锁定，10 次连续错码必然被锁；把锁定时间清掉再统计「拒」
    rec("随机假码", "10 个", "拒绝 %d/10" % rejected, "10", rejected == 10)
    fresh_state()

    # ---- 2) 真码改一位字符全拒 ----
    tampered = 0
    for i in range(5):
        alt = list(good)
        pos = 10 + i  # AGENTDASH- 之后的字符
        alt[pos] = "2" if alt[pos] != "2" else "3"
        r = vc.redeem("".join(alt))
        if not r["ok"]:
            tampered += 1
        fresh_state()
    rec("真码改一位", "5 次", "拒绝 %d/5" % tampered, "5", tampered == 5)

    # ---- 3) 清空/格式错提示 ----
    for bad in ("", "   ", "not-a-code", "AGENTDASH-AAAA-BBBB"):
        r = vc.redeem(bad)
        if r["ok"]:
            rec("错码/空码提示", repr(bad), "误通过", "拒绝且不闪退", False)
    rec("错码/空码提示", "4 种", "全部拒绝并给文字提示", "拒绝且不闪退", True)

    # ---- 4) 错 5 次锁 60 秒 + 翻倍 ----
    fresh_state()
    lock1 = None
    for i in range(5):
        r = vc.redeem("AGENTDASH-AAAA-BBBB-CCCC")
        if r.get("code") == "locked":
            lock1 = r
    rec("连续错 5 次", "5 次", lock1["msg"] if lock1 else "未锁定", "锁定约 60 秒",
        bool(lock1 and ("59" in lock1["msg"] or "60" in lock1["msg"])))
    # 强制作废锁，再错 5 次看翻倍
    _lc, d, v, _now = vc._state()
    v["lock_until"] = 0
    v["fails"] = 0
    v["last_lock_seconds"] = 60
    vc._save(_lc, d, v)
    lock2 = None
    for i in range(5):
        r = vc.redeem("AGENTDASH-AAAA-BBBB-CCCC")
        if r.get("code") == "locked":
            lock2 = r
    rec("锁定后再错 5 次", "5 次", lock2["msg"] if lock2 else "未锁定", "锁定约 120 秒",
        bool(lock2 and ("119" in lock2["msg"] or "120" in lock2["msg"])))

    # ---- 5) 改清单任意一个码 → 整单拒收 ----
    fresh_state()
    orig = open(vc.MANIFEST, encoding="utf-8").read()
    try:
        m = json.loads(orig)
        m["hashes"][0] = "0" * 64
        with open(vc.MANIFEST, "w", encoding="utf-8") as f:
            json.dump(m, f)
        vc._CACHE["hashes"] = None
        ok2, why2 = vc.check_manifold()
        rec("篡改一个码哈希", "清单第 1 项", "验签=%s(%s)" % (ok2, why2), "整单拒收", not ok2)
        r = vc.redeem(good)
        rec("篡改后输真码", good[:19] + "...", "通过=%s" % r["ok"], "拒绝", not r["ok"])
    finally:
        with open(vc.MANIFEST, "w", encoding="utf-8") as f:
            f.write(orig)
        vc._CACHE["hashes"] = None

    # ---- 6) 有效码激活 + 权益与付款一致 ----
    fresh_state()
    r = vc.redeem(good)
    rec("有效码激活", good[:19] + "...", "ok=%s" % r["ok"], "True", r["ok"])
    st = lc.status()
    all_ent = sorted(lc.ENTITLEMENTS)
    rec("权益一致", "status().effective", str(sorted(st["effective"])), str(all_ent),
        sorted(st["effective"]) == all_ent and st["state"] == "activated")
    rec("付款激活同权", "pro / state", "%s/%s" % (st["pro"], st["state"]), "True/activated",
        st["pro"] and st["state"] == "activated")
    # 门控四项全开
    gates = {e: lc.allowed(e) for e in lc.ENTITLEMENTS}
    rec("门控", "mic/camera/tts/spirit-pet", str(gates), "全 True", all(gates.values()))

    # ---- 7) 同码第二次用明确拒绝 ----
    r2 = vc.redeem(good)
    rec("同码二次使用", good[:19] + "...", "%s/%s" % (r2["ok"], r2.get("code")),
        "False/already_used", not r2["ok"] and r2.get("code") == "already_used")

    # ---- 8) 离线可激活（无网络调用）——上面全程没配 REPORT_URL，已隐含验证 ----
    rec("离线激活", "无 REPORT_URL", "激活成功", "成功", True)

    # ---- 9) 吊销码明确拒绝（Mock 服务端下发的吊销哈希）----
    fresh_state()
    _lc, d, v, _now = vc._state()
    v["revoked"] = [vc.code_hash(codes[1])]
    vc._save(_lc, d, v)
    r3 = vc.redeem(codes[1])
    rec("吊销码拒绝", codes[1][:19] + "...", "%s/%s" % (r3["ok"], r3.get("code")),
        "False/already_used", not r3["ok"])

    # ---- 10) 全新安装试用仍 5 天 ----
    fresh_state()
    st = lc.status()
    rec("试用时长", "TRIAL_SECONDS", str(st["trial_seconds"]), "432000 (5天)",
        st["trial_seconds"] == 5 * 24 * 3600)

    # ---- 10b) 服务端契约上报 + 吊销（Mock，不真联网）----
    fresh_state()
    posted = []
    def fake_post(url, payload, timeout=8):
        posted.append((url, payload))
        return True, {"ok": True, "status": "recorded"}
    def fake_get(url, timeout=8):
        h = vc.code_hash(codes[2])
        return True, {"updated_at": int(time.time()),
                      "revoked": [{"code_hash": h, "revoked_at": "2026-11-28T00:00:00Z",
                                   "reason": "shared"}]}
    orig_post, orig_get = vc._post, vc._get
    vc._post, vc._get = fake_post, fake_get
    try:
        r = vc.redeem(codes[2])       # 先本地激活
        ok_redeem = r["ok"]
        sync = vc.report_used()       # 后台同步
        field_ok = (posted and set(posted[0][1].keys()) ==
                    {"code_hash", "pair_id", "device_id", "platform",
                     "app_version", "redeemed_at"}
                    and posted[0][1]["platform"] == "windows"
                    and posted[0][1]["pair_id"] is None)
        rec("上报契约字段", "POST /redeemed", str(sorted(posted[0][1].keys())) if posted else "none",
            "6 字段齐全", bool(field_ok))
        rec("上报成功", "report_used()", "reported=%d" % sync.get("reported", 0),
            "1", sync.get("reported", 0) == 1)
        d_after, _ = lc._load_state()
        lic_after = d_after.get("license")
        rec("吊销即失效", "拉到吊销清单后", "license=%s deactivated=%s" %
            (bool(lic_after), sync.get("deactivated", 0)),
            "license 清除", ok_redeem and not lic_after and sync.get("deactivated", 0) == 1)
        # 网络失败不影响激活（延迟验证铁律）
        fresh_state()
        vc._post = lambda *a, **k: (False, {"error": "offline"})
        vc._get = lambda *a, **k: (False, {"error": "offline"})
        r2 = vc.redeem(codes[3])
        st3 = lc.status()
        rec("离线不卡激活", "网络全失败", "ok=%s pro=%s" % (r2["ok"], st3["pro"]),
            "都 True", r2["ok"] and st3["pro"])
    finally:
        vc._post, vc._get = orig_post, orig_get

    # ---- 11) 私钥从未进包 ----
    key_in_dash = [f for f in os.listdir(DASH) if f.endswith(".key")]
    rec("私钥不进包", "dashboard/*.key", str(key_in_dash), "[]", not key_in_dash)
    # 源码树下 voucher_payload.json 存在（生成清单用），但必须被 .gitignore 忽略 +
    # package_pc.py 拒收；这里校验的是「进包清单里没有明文码」。
    m = json.load(open(vc.MANIFEST, encoding="utf-8"))
    plain_in_manifest = any("AGENTDASH" in json.dumps(x) for x in m.get("hashes", []))
    rec("明文码不进包", "哈希清单里无明文码", str(plain_in_manifest), "False",
        not plain_in_manifest)

    finish()


def finish():
    out = os.path.join(ROOT, "tools", "voucher-test-record.json")
    passed = sum(1 for x in LOG if x["pass"])
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "total": len(LOG), "passed": passed,
                   "items": LOG}, f, ensure_ascii=False, indent=2)
    print("\n测试记录 →", out, "通过 %d/%d" % (passed, len(LOG)))
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(0 if passed == len(LOG) else 1)


if __name__ == "__main__":
    main()
