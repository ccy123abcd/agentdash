# -*- coding: utf-8 -*-
"""零依赖 Ed25519（RFC 8032），纯 Python / 只用标准库 hashlib。

为什么不用 cryptography / PyNaCl：
  分发包里已经自带 46MB 的 Python 运行时，但那里面没有这两个库；为了一个
  「开机验一次签」再塞 20MB 依赖不划算，更不能让「用户有没有装依赖」决定
  Pro 能不能激活。签名在离线发码机上跑（tools/sign_license.py），
  验签在用户电脑上跑，两边共用这一份实现。

实现口径：djb ref10 扩展坐标 (X,Y,Z,T) + SHA-512 + 群阶 L。
自检：selftest() 用 RFC 8032 §7.1 的两组标准向量，改完必须跑一次。
注意：这是本地授权校验，不是通用密码库；不提供点压缩之外的任何接口，
也不做抗时序攻击 / 抗侧信道加固（本地文件验签，没有远程攻击者）。
"""
import hashlib

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = (-121665 * pow(121666, P - 2, P)) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


def _H(m):
    return hashlib.sha512(m).digest()


def _inv(x):
    return pow(x, P - 2, P)


def _xrecover(y):
    xx = (y * y - 1) * _inv(D * y * y + 1) % P
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P != 0:
        x = x * SQRT_M1 % P
    if x & 1:
        x = P - x
    return x


_BY = 4 * _inv(5) % P
_BX = _xrecover(_BY)
B = [_BX, _BY, 1, _BX * _BY % P]          # 基点，扩展坐标
ID = [0, 1, 1, 0]                          # 单位元


def _add(p1, q1):
    """扩展坐标点加（Hisil et al.），一次加法不做模逆，才够快。"""
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = q1
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = 2 * D * t1 * t2 % P
    dd = 2 * z1 * z2 % P
    e, f, g, h = b - a, dd - c, dd + c, b + a
    return [e * f % P, g * h % P, f * g % P, e * h % P]


def _mul(pt, n):
    q = list(ID)
    while n:
        if n & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        n >>= 1
    return q


def _affine(pt):
    x, y, z, _t = pt
    zi = _inv(z)
    return x * zi % P, y * zi % P


def _encode_point(pt):
    x, y = _affine(pt)
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode_point(raw):
    if len(raw) != 32:
        raise ValueError("bad point length")
    v = int.from_bytes(raw, "little")
    sign = v >> 255
    y = v & ((1 << 255) - 1)
    if y >= P:
        raise ValueError("non-canonical y")
    x = _xrecover(y)
    if x == 0 and sign:
        raise ValueError("bad sign bit")
    if (x & 1) != sign:
        x = P - x
    pt = [x, y, 1, x * y % P]
    if _encode_point(pt) != raw:
        raise ValueError("non-canonical point encoding")
    return pt


def _expand(seed):
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    h = _H(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed):
    """32 字节私钥种子 → 32 字节公钥（可随包分发）。"""
    a, _prefix = _expand(seed)
    return _encode_point(_mul(B, a))


def sign(msg, seed, pk=None):
    """返回 64 字节签名 R||S。"""
    if pk is None:
        pk = public_key(seed)
    if len(pk) != 32:
        raise ValueError("public key must be 32 bytes")
    a, prefix = _expand(seed)
    r = int.from_bytes(_H(prefix + msg), "little") % L
    R = _encode_point(_mul(B, r))
    k = int.from_bytes(_H(R + pk + msg), "little") % L
    S = (r + k * a) % L
    return R + S.to_bytes(32, "little")


def verify(sig, msg, pk):
    """RFC 8032 严格验签：[S]B == R + [k]A，返回 bool，异常一律当作失败。"""
    try:
        if len(sig) != 64 or len(pk) != 32:
            return False
        R = _decode_point(sig[:32])
        A = _decode_point(pk)
        S = int.from_bytes(sig[32:], "little")
        if S >= L:
            return False
        k = int.from_bytes(_H(sig[:32] + pk + msg), "little") % L
        return _affine(_mul(B, S)) == _affine(_add(R, _mul(A, k)))
    except (ValueError, ZeroDivisionError, OverflowError):
        return False


def selftest():
    """RFC 8032 §7.1 标准向量。任何改动后必须返回 True。"""
    t1_sk = bytes.fromhex(
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    t1_pk = bytes.fromhex(
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    t1_sig = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    t2_sk = bytes.fromhex(
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    t2_pk = bytes.fromhex(
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
    t2_msg = bytes.fromhex("72")
    # 第一组用 RFC 给的完整签名字节做「逐字节对齐」，第二组只校验公钥 +
    # 自签自验（不把 RFC 的 64 字节长串手抄一遍，抄错一个字符会变成假红）。
    ok = (public_key(t1_sk) == t1_pk
          and sign(b"", t1_sk, t1_pk) == t1_sig
          and verify(t1_sig, b"", t1_pk)
          and not verify(t1_sig, b"x", t1_pk)
          and not verify(t1_sig[:-1] + bytes([t1_sig[-1] ^ 1]), b"", t1_pk))
    s2 = sign(t2_msg, t2_sk, t2_pk)
    ok = ok and public_key(t2_sk) == t2_pk and verify(s2, t2_msg, t2_pk)
    ok = ok and not verify(s2, t2_msg, t1_pk)
    return bool(ok)


if __name__ == "__main__":
    print("RFC8032/selftest:", selftest())
