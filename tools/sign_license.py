# -*- coding: utf-8 -*-
"""AgentDash S3 · 离线激活码签发工具（只给发码人用，绝不进分发包）。

用法（在本项目根目录执行，用自带的 Python）：

  1) 首次生成密钥对（只需一次；私钥放在仓库之外）
     runtime/python/python.exe tools/sign_license.py --genkey

  2) 把输出的 PUBLIC_KEY_HEX 填进 dashboard/license_core.py，再自检一次
     runtime/python/python.exe -c "import sys;sys.path.insert(0,'dashboard');import license_core;print(license_core.PUBLIC_KEY_HEX)"

  3) 给用户发码：先让用户在「电脑端看板 → 设置 → Pro 授权」复制 32 位设备码
     runtime/python/python.exe tools/sign_license.py --fp E965173FFED4C3561256F059640AEE04
     runtime/python/python.exe tools/sign_license.py --fp <设备码> --out D:/codes/order-001.txt

  4) 校验一张码（只读，不接触私钥）
     runtime/python/python.exe tools/sign_license.py --check "AD3-XXXXXXXX-..."

安全约束（脚本会强制，别绕过）：
  * 私钥路径必须在仓库根目录之外，且不能在 dist/ 内；脚本会拒绝仓库内路径。
  * 私钥文件只是 32 字节种子，永远不写进仓库 / 分发包 / 文档 / 日志。
  * 没有通用码、没有测试码、没有 --test 后门；每次签发都必须给真实设备码。
  * 签出的码自带 Ed25519 签名（覆盖设备指纹 + 权益位 + 签发时间 + 码编号），
    改一个字符就验不过；码本身不是秘密，可以明文发给用户。
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
if DASH not in sys.path:
    sys.path.insert(0, DASH)

import ed25519_pure          # noqa: E402
import license_core as L     # noqa: E402

DEFAULT_KEYDIR = os.path.join(os.path.dirname(ROOT), "_keys", "agentdash_s3")
PRIVATE_NAME = "private.key"
PUBLIC_NAME = "public.key"


def _inside(path, parent):
    try:
        return os.path.commonpath([os.path.realpath(path),
                                   os.path.realpath(parent)]) == os.path.realpath(parent)
    except Exception:
        return False


def _assert_external(path, what):
    """私钥 / 输出码都不许落在仓库里（会被 git add -A 带进版本库）。"""
    if _inside(path, ROOT) or _inside(path, os.path.join(ROOT, "dist")):
        raise SystemExit("拒绝：%s 不能放在仓库目录内：%s" % (what, path))
    if _inside(path, os.path.dirname(os.path.abspath(sys.executable))):
        raise SystemExit("拒绝：%s 不能放在自带 Python 运行时里：%s" % (what, path))


def _seed_from(path):
    _assert_external(path, "私钥")
    with open(path, "r", encoding="ascii") as f:
        h = f.read().strip().upper()
    if len(h) != 64 or any(c not in "0123456789ABCDEF" for c in h):
        raise SystemExit("私钥文件损坏：应为 64 位十六进制")
    return bytes.fromhex(h)


def genkey(keydir):
    _assert_external(keydir, "密钥目录")
    os.makedirs(keydir, exist_ok=True)
    pk_path = os.path.join(keydir, PRIVATE_NAME)
    pub_path = os.path.join(keydir, PUBLIC_NAME)
    if os.path.exists(pk_path):
        seed = _seed_from(pk_path)
        print("私钥已存在，未覆盖：", pk_path)
    else:
        import secrets
        seed = secrets.token_bytes(32)
        with open(pk_path, "w", encoding="ascii") as f:
            f.write(seed.hex().upper())
        print("已生成私钥：", pk_path)
    pk = ed25519_pure.public_key(seed)
    with open(pub_path, "w", encoding="ascii") as f:
        f.write(pk.hex().upper())
    print("已写入公钥：", pub_path)
    print("PUBLIC_KEY_HEX =", pk.hex().upper())
    print("把上面这行填进 dashboard/license_core.py 的 PUBLIC_KEY_HEX。")
    print("私钥请离线备份；丢了就再也发不出有效激活码。")


def issue(args):
    if args.out:                      # 先拦，别把码先打出来再拒绝落盘
        _assert_external(args.out, "码文件")
    seed = _seed_from(args.key)
    if ed25519_pure.public_key(seed) != bytes.fromhex(L.PUBLIC_KEY_HEX):
        raise SystemExit("拒绝：这把私钥和 license_core.PUBLIC_KEY_HEX 不是一对，"
                         "签出来的码会全部验不过。")
    ent = None
    if args.ent:
        ent = [x.strip() for x in args.ent.split(",") if x.strip()]
    cid = None
    if args.cid:
        c = args.cid.strip().upper().replace("-", "")
        if len(c) != 12 or any(ch not in "0123456789ABCDEF" for ch in c):
            raise SystemExit("--cid 必须是 12 位十六进制（6 字节）")
        cid = bytes.fromhex(c)
    body = L.build_body(args.fp, ent=ent, cid=cid)
    code = L.sign_code(body, seed)
    # 签完立刻用本机公钥验一次，避免「发出去才发现验不过」。
    pay = L.verify_code(code)
    print("设备码 :", pay["fp"])
    print("权益   :", ", ".join(pay["ent"]))
    print("签发   :", pay["iat"], " 码编号:", pay["cid"])
    print("激活码 :")
    print(code)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(code + "\n")
        print("已写入:", args.out)


def check(code):
    try:
        pay = L.verify_code(code)
    except L.LicenseError as e:
        print("无效：", e.code, e.msg)
        return 1
    print("有效：", pay["fp"], ", ".join(pay["ent"]), "iat=", pay["iat"],
          "cid=", pay["cid"])
    return 0


def main():
    ap = argparse.ArgumentParser(description="AgentDash S3 离线发码")
    ap.add_argument("--genkey", action="store_true", help="生成密钥对（只做一次）")
    ap.add_argument("--keydir", default=DEFAULT_KEYDIR, help="密钥目录（必须在仓库外）")
    ap.add_argument("--key", default=None, help="私钥文件路径（默认密钥目录下的 private.key）")
    ap.add_argument("--fp", help="用户设备码，32 位十六进制")
    ap.add_argument("--ent", help="权益，逗号分隔；默认全部 mic,camera,tts,spirit-pet")
    ap.add_argument("--cid", help="码编号，12 位十六进制；默认随机")
    ap.add_argument("--out", help="把码写到文件（不许落在仓库内）")
    ap.add_argument("--check", help="只校验一张码，不接触私钥")
    args = ap.parse_args()

    if args.genkey:
        return genkey(args.keydir)
    if args.check:
        return check(args.check)
    if not args.fp:
        ap.error("签发必须给 --fp（用户设备码）；没有通用码 / 测试码")
    if not args.key:
        args.key = os.path.join(args.keydir, PRIVATE_NAME)
    return issue(args)


if __name__ == "__main__":
    sys.exit(main() or 0)
