# -*- coding: utf-8 -*-
"""交付件隐私红线扫描 —— 每次出包必跑（v1.31 起，用户 2026-11-30 定为红线）。

红线：**交付件里不许出现开发机自己的网络信息、凭证、本机路径。**
这条红线是有真实事故的：`MainActivity` 里写死
`FALLBACK_IP = "192.168.1.x"`（开发机的 WLAN 地址）和
`USB_FALLBACK = {"192.168.42.x"}`（旧的 RNDIS 地址），从 v0.06 一路发到 v1.29 ——
每一个发出去的 APK 都带着它们。**APK 里的常量是编译进 dex 的，发出去就收不回来**，
只能靠这层闸门挡住下一次。

用法：
  runtime/python/python.exe tools/scan_private.py apk/dist/agent-dash.apk
  runtime/python/python.exe tools/scan_private.py dist/AgentDash-v1.31.aab dist/AgentDash-PC-v1.31.zip
  runtime/python/python.exe tools/scan_private.py --self-test     # 自检：拿老包验一遍该报错

命中即退出码 1（`apk/build.py` 已接成构建闸门，命中就不出包）。
"""
import json
import os
import re
import socket
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许出现的地址：通用占位 / 协议保留，跟开发机无关，谁看都一样。
IP_ALLOW = {
    "0.0.0.0", "127.0.0.1", "255.255.255.255",
    "192.168.1.1",       # FALLBACK_IP 的通用占位（路由器网关），见 MainActivity 注释
}

RE_PRIVATE_IP = re.compile(
    rb"(?<![\d.])("
    rb"10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    rb"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    rb"|192\.168\.\d{1,3}\.\d{1,3}"
    rb"|169\.254\.\d{1,3}\.\d{1,3}"
    rb")(?![\d.])"
)
# 公网 IP 字面量：不直接拦（怕误伤），但列出来让人看一眼 —— 包里不该有写死的公网地址。
RE_ANY_IP = re.compile(rb"(?<![\d.])(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?![\d.])")
RE_SECRET = re.compile(rb"(sk-[A-Za-z0-9]{16,}|api[_-]?key\s*[=:]\s*[\"']?[A-Za-z0-9]{8,})", re.I)

# 这些目录里出现的 IP / 路径**不是我们的信息**，扫了只会淹掉真问题：
#   · runtime/python/Lib  —— Python 标准库与第三方包自带示例（ipaddress.py、psutil、pip 里的 10.x）
#   · runtime/python/DLLs、runtime/python/*.exe|dll —— 官方解释器二进制里的构建机路径
#   · _vendor/            —— 项目自带的第三方（segno 等）
#   · platform-tools/     —— adb 官方二进制
# ⚠️ 白名单只按**目录**放行，不按单个文件名 —— 往这里加项目自己的目录 = 改红线。
SKIP_PREFIX = (
    "runtime/python/",
    "platform-tools/",
    "_vendor/",
)


def _skip(name):
    n = name.replace("\\", "/")
    while n.startswith("./"):
        n = n[2:]
    # 去掉打包时的顶层目录（AgentDash-vX.YZ/）
    parts = n.split("/", 1)
    if len(parts) == 2 and parts[0].startswith("AgentDash"):
        n = parts[1]
    return any(n.startswith(p) or ("/" + p) in n for p in SKIP_PREFIX)


def local_ips():
    """本机真实 IPv4（socket 探测 + ipconfig 兜底），命中等同于把开发机地址打进包。"""
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.add(info[4][0])
    except Exception:
        pass
    try:
        import subprocess
        txt = subprocess.run(["ipconfig"], capture_output=True, timeout=8).stdout.decode(
            "gbk", "replace")
        out |= set(re.findall(r"IPv4[^\d]*(\d{1,3}(?:\.\d{1,3}){3})", txt))
    except Exception:
        pass
    return {ip for ip in out if not ip.startswith("127.")}


def real_token():
    p = os.path.join(ROOT, "dashboard", "apps.json")
    try:
        return (json.load(open(p, encoding="utf-8")).get("token") or "").strip()
    except Exception:
        return ""


def entries(path):
    """统一成 (条目名, 字节) 列表：apk/aab/zip 逐条目解压，其它文件整读。"""
    if path.lower().endswith((".apk", ".aab", ".zip", ".jar")):
        with zipfile.ZipFile(path) as z:
            return [(n, z.read(n)) for n in z.namelist()]
    with open(path, "rb") as f:
        return [(os.path.basename(path), f.read())]


def scan(path, ips, token):
    """返回 (errors, warnings)。errors 非空 = 不许发；warnings 只是让人看一眼。"""
    bad, warn = [], []
    pats = []
    for ip in ips:
        pats.append(("本机真实 IP", ip.encode()))
    if token and len(token) >= 8:
        pats.append(("本机真实 token", token.encode()))
    # 开发机路径前缀。反斜杠单独拼（chr(92)）—— 本文件自己也要随源码包发出去，
    # 写成完整字面量的话，扫描器会把「自己」判成命中，那就没法用了。
    _BS = chr(92)
    for s in ("E:" + _BS + "Projects", "D:" + _BS + "Desktop", "C:" + _BS + "Users",
              os.path.expanduser("~")):
        pats.append(("本机路径", s.encode("utf-8", "replace")))
    for name, blob in entries(path):
        if _skip(name):
            continue
        for label, pat in pats:
            if pat and pat in blob:
                bad.append((label, name, pat.decode("utf-8", "replace")))
        for m in RE_PRIVATE_IP.finditer(blob):
            ip = m.group(1).decode()
            if ip not in IP_ALLOW:
                bad.append(("内网 IP 字面量", name, ip))
        for m in RE_ANY_IP.finditer(blob):
            ip = m.group(1).decode()
            if ip in IP_ALLOW or RE_PRIVATE_IP.fullmatch(ip.encode()):
                continue
            if name.startswith("META-INF/"):
                continue          # 签名文件里有 JDK 版本号（17.0.20.1），不是 IP
            if any(ip in h[2] for h in bad):
                continue
            warn.append(("公网 IP 字面量", name, ip))
        for m in RE_SECRET.finditer(blob):
            bad.append(("疑似密钥", name, m.group(0)[:24].decode("utf-8", "replace")))
    return bad, warn


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--self-test":
        # 自检用：老包（v1.29）里确实带着开发机地址，扫它必须报错，否则闸门是假的
        victim = os.path.join(ROOT, "dist", "_archive", "AgentDash-v1.29-play.apk")
        if not os.path.isfile(victim):
            print("自检跳过：找不到 %s" % victim)
            return 0
        bad, _ = scan(victim, local_ips(), real_token())
        print("自检：老包命中 %d 处 → %s" % (len(bad), "闸门有效" if bad else "闸门失效！"))
        for b in bad[:5]:
            print("   ", b)
        return 0 if bad else 1

    ips, token = local_ips(), real_token()
    print("本机地址：%s" % (", ".join(sorted(ips)) or "（取不到）"))
    total = 0
    for p in argv:
        if not os.path.isfile(p):
            print("[跳过] 不存在：%s" % p)
            continue
        bad, warn = scan(p, ips, token)
        total += len(bad)
        if not bad:
            print("[干净] %s" % p)
        else:
            print("[命中] %s —— %d 处" % (p, len(bad)))
            seen = set()
            for label, entry, hit in bad:
                k = (label, entry, hit)
                if k in seen:
                    continue
                seen.add(k)
                print("   %-14s %-28s %s" % (label, entry, hit))
        for label, entry, hit in warn[:5]:
            print("   [留意] %-12s %-28s %s" % (label, entry, hit))
    print()
    # v1.33：Inno Setup 的 exe 是 lzma2 整包压缩，**里面那层扫不出来**。
    # 真正的判据是同一份内容的 zip（exe 就是 zip 解开后的那份文件），所以两件一起扫、
    # 以 zip 的结论为准。只扫 exe 看到「干净」不代表干净。
    if any(str(p).lower().endswith(".exe") for p in argv):
        print("提示：exe 是压缩包，内部字符串扫不到；请同时扫同一版本的 zip，以 zip 结论为准。")
    print("结论：%s" % ("零命中，可以发" if total == 0 else "命中 %d 处，不许发" % total))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
