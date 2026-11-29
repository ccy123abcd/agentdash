#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.09 兑换码工具：生成随机码 + 签名「码哈希清单」（私钥不进仓库/包/附件）。

设计（加固点）：
  - 100 个码离线随机生成，格式 AGENTDASH-XXXX-XXXX-XXXX，字符集去 0/O、1/I/L。
  - **进包的清单只放码的 SHA-256，不放明文码**：任何人解压包只能看到哈希，
    没法反推 60bit 随机码；也就没法白嫖推广码。明文码 txt 只交 LABOR 附件。
  - 清单由 Morty 的离线私钥签名（Ed25519）；App 里只嵌公钥，先验签再认码。
  - App 里没有任何生成码的算法 / 种子 / 规律。

流程：
  1) python tools/voucher_tool.py gen 100
     → dashboard/voucher_payload.json（明文码，绝不进包，只用来交附件）
     → tools/voucher_codes.txt（每行一个明文码，交 LABOR 附件）
  2) 生产：Morty 用他的离线私钥对 payload 的 canonical bytes 签名 → 回传 sig(hex)+pub(hex)
  2b) 开发：python tools/voucher_tool.py sign --key E:/Projects/_keys/.../voucher_dev.key
     → dashboard/voucher_manifest.json（哈希清单+sig）+ voucher_pubkey.json（公钥）
  3) python tools/voucher_tool.py check
"""
import argparse
import hashlib
import json
import os
import secrets
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DASH)
import ed25519_pure  # noqa: E402

# 去掉易混淆的 0/O、1/I/L（31 个可用字符），每组 4 位 × 3 组 ≈ 59.5 bit 随机量
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
PAYLOAD = os.path.join(DASH, "voucher_payload.json")   # 明文码，不进包
CODES_TXT = os.path.join(TOOLS, "voucher_codes.txt")   # 明文码附件，不进包
MANIFEST = os.path.join(DASH, "voucher_manifest.json") # 哈希清单+sig，进包
PUBKEY = os.path.join(DASH, "voucher_pubkey.json")     # 公钥，进包
SIG_DOMAIN = b"AgentDash-Voucher-v1\n"


def code_hash(code):
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def _code():
    return "AGENTDASH-" + "-".join(
        "".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))


def canonical(hashes):
    return SIG_DOMAIN + json.dumps({"v": 1, "hashes": sorted(hashes)},
                                   sort_keys=True, separators=(",", ":")).encode("utf-8")


def gen(n):
    codes, seen = [], set()
    while len(codes) < n:
        c = _code()
        if c not in seen:
            seen.add(c)
            codes.append(c)
    with open(PAYLOAD, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "count": len(codes), "codes": codes}, f,
                  ensure_ascii=False, indent=2)
    with open(CODES_TXT, "w", encoding="utf-8") as f:
        f.write("\n".join(codes) + "\n")
    print("生成", len(codes), "个码 →", PAYLOAD, "/", CODES_TXT)
    print("待签 sha256(canonical hashes) =",
          hashlib.sha256(canonical([code_hash(c) for c in codes])).hexdigest())


def sign(key_path):
    seed = bytes.fromhex(open(key_path, encoding="utf-8").read().strip())
    if len(seed) != 32:
        sys.exit("私钥 seed 必须是 32 字节 hex")
    codes = json.load(open(PAYLOAD, encoding="utf-8"))["codes"]
    hashes = sorted(code_hash(c) for c in codes)
    pk = ed25519_pure.public_key(seed)
    sig = ed25519_pure.sign(canonical(hashes), seed, pk)
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "alg": "ed25519", "sig": sig.hex(),
                   "hashes": hashes}, f, indent=2)
    with open(PUBKEY, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "alg": "ed25519", "pub": pk.hex()}, f, indent=2)
    print("已签", len(hashes), "个哈希 →", MANIFEST)
    print("公钥 →", PUBKEY, pk.hex())


def check():
    m = json.load(open(MANIFEST, encoding="utf-8"))
    p = json.load(open(PUBKEY, encoding="utf-8"))
    ok = ed25519_pure.verify(bytes.fromhex(m["sig"]), canonical(m["hashes"]),
                             bytes.fromhex(p["pub"]))
    n_dup = len(m["hashes"]) - len(set(m["hashes"]))
    print("签名验证:", "OK" if ok else "FAIL",
          "| 哈希数:", len(m["hashes"]), "| 重复:", n_dup)
    return 0 if ok and not n_dup else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("n", type=int, nargs="?", default=100)
    s = sub.add_parser("sign")
    s.add_argument("--key", required=True)
    sub.add_parser("check")
    a = ap.parse_args()
    if a.cmd == "gen":
        gen(a.n)
    elif a.cmd == "sign":
        sign(a.key)
    elif a.cmd == "check":
        sys.exit(check())


if __name__ == "__main__":
    main()
