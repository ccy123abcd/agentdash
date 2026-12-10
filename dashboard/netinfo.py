# -*- coding: utf-8 -*-
"""网卡探测 + 优先级排序：USB 网络共享优先，WiFi 只当兜底。

手机推流要连电脑，电脑可能有多个地址可达：
    192.168.42.x     USB 网络共享（RNDIS）—— 走线，1ms 级，不受路由器干扰
    192.168.1.1      WiFi 网关 —— 可能被路由器跨频段客户端隔离挡掉
（v1.33：原来这里写的是开发机实际的 RNDIS 地址，属于开发机的网络信息，换成 Android
  网络共享的通用示例网段。代码本身是按网卡实时探测的，不依赖这个例子。）
所以给手机一份「有序候选表」，USB 排第一，WiFi 排第二。
手机端 CamService 按顺序连，连上哪个记哪个，断了自动换下一个，
并且每隔一分钟回头试一次首选，USB 一恢复就自动切回去。

Windows 的网卡「名称」是本地化的（中文系统叫「以太网 3」），
所以这里不认名称，只认 ipconfig 里的「描述」里的关键字，
配合 IPv4 行解析，中英文系统都能用。
"""

import re
import subprocess
import time

_IPV4 = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")

_CACHE = {"at": 0.0, "data": None}
_CACHE_TTL = 10.0

# 关键：本服务用 pythonw 跑（没有控制台），如果子进程不带 CREATE_NO_WINDOW，
# 每跑一次 ipconfig 就会闪一个黑窗口。0x08000000 = CREATE_NO_WINDOW
_NO_WIN = 0x08000000

# 描述里的关键字（全部小写比较）
_USB_HINTS = ("rndis", "remote ndis", "usb ethernet", "android")
_WIFI_HINTS = ("wireless", "wi-fi", "wifi", "wlan", "802.11", "wi-fi 6")
_VPN_HINTS = ("tailscale", "wireguard", "openvpn", "tap-", "wintun")


def _decode(raw):
    for enc in ("mbcs", "utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


def _usable(ip):
    if ip.startswith(("127.", "0.", "169.254.", "255.")):
        return False
    last = ip.rsplit(".", 1)[-1]
    return last not in ("0", "255")


def _scan():
    """返回 [{'ip':.., 'kind':'usb'|'wifi'|'vpn'|'other', 'desc':..}]，按发现顺序。"""
    try:
        raw = subprocess.run(["ipconfig", "/all"], capture_output=True,
                             timeout=8, creationflags=_NO_WIN).stdout
    except Exception:
        return []
    text = _decode(raw)
    out = []
    for blk in re.split(r"\r?\n\s*\r?\n", text):
        ip = ""
        for line in blk.splitlines():
            if "ipv4" in line.lower():
                m = _IPV4.search(line)
                if m:
                    ip = m.group(1)
                    break
        if not ip or not _usable(ip):
            continue
        low = blk.lower()
        desc = ""
        for line in blk.splitlines():
            if "ndis" in line.lower() or "wireless" in line.lower() \
                    or "802.11" in line.lower() or "tailscale" in line.lower():
                desc = line.split(":", 1)[-1].strip()
                break
        if any(h in low for h in _USB_HINTS):
            kind = "usb"
        elif any(h in low for h in _WIFI_HINTS):
            kind = "wifi"
        elif any(h in low for h in _VPN_HINTS):
            kind = "vpn"
        else:
            kind = "other"
        out.append({"ip": ip, "kind": kind, "desc": desc})
    return out


def info(force=False):
    """{'usb':.., 'wifi':.., 'order':[...], 'items':[...]}；3 秒缓存，避免刷状态时狂跑 ipconfig。"""
    now = time.time()
    if not force and _CACHE["data"] is not None and now - _CACHE["at"] < _CACHE_TTL:
        return _CACHE["data"]

    items = _scan()
    usb = next((i["ip"] for i in items if i["kind"] == "usb"), "")
    wifi = next((i["ip"] for i in items if i["kind"] == "wifi"), "")

    order = []
    for ip in ([usb] if usb else []) + ([wifi] if wifi else []) + [i["ip"] for i in items]:
        if ip and ip not in order:
            order.append(ip)

    data = {"usb": usb, "wifi": wifi, "order": order, "items": items}
    _CACHE["at"] = now
    _CACHE["data"] = data
    return data


def link_of(ip):
    """这个客户端地址走的是哪条链路：usb / wifi / other。"""
    return link_of_in(ip, info())


def link_of_in(ip, data):
    """link_of 的纯函数版：只按传入的 data 判断，便于单测（v1.60）。"""
    if not ip:
        return "other"
    for kind in ("usb", "wifi"):
        base = data.get(kind) or ""
        if base and ip.rsplit(".", 1)[0] == base.rsplit(".", 1)[0]:
            return kind
    return "other"


def reply_ip_for(src_ip, data=None, via=None):
    """v1.60：UDP 发现回包选地址 —— 按请求来源链路走，不再无条件 USB 优先。

    事故：休眠恢复后 Windows 弹「USB 网络连接」确认框，用户没点之前
    RNDIS 网段实际不通、手机只有 WiFi。旧逻辑 `usb or local_ip_for()`
    会把 PC 缓存的 USB IP 回给手机，手机拿到一个到不了的地址，一直卡在
    「正在寻找电脑」，必须手动点掉弹窗才连上。

    现在从哪条链路收到请求就回哪条链路的地址：
      · USB 网段来的请求 → 回 USB（保留原有 USB 优先，媒体推流仍走 USB）
      · WiFi 网段来的请求 → 回 WiFi（休眠恢复的修复点）
      · 认不出来源（中间网络 / 跨网段）→ 按系统路由选，最后才 USB/WiFi 兜底

    data 可注入以便单测；via 是 server 侧 local_ip_for(src_ip) 的结果。
    """
    d = data if data is not None else info(force=True)
    link = link_of_in(src_ip, d)
    if link == "usb" and d.get("usb"):
        return d["usb"]
    if link == "wifi" and d.get("wifi"):
        return d["wifi"]
    return via or d.get("usb") or d.get("wifi") or None


def hosts_csv():
    """给手机的候选主机串，USB 在前。"""
    return ",".join(info()["order"])


if __name__ == "__main__":
    d = info(force=True)
    print("USB :", d["usb"] or "(无)")
    print("WiFi:", d["wifi"] or "(无)")
    print("顺序:", " -> ".join(d["order"]) or "(无)")
    for i in d["items"]:
        print("  -", i["kind"].ljust(5), i["ip"].ljust(16), i["desc"])
