# -*- coding: utf-8 -*-
"""读取 Windows 三个角色的默认音频端点（录音 / 播放）。

为什么需要它：Windows 的"默认设备"不是一个，而是三个角色各有一个：
  eConsole(0)         = 设置里那个"默认设备"，大部分播放/录音软件用这个
  eMultimedia(1)      = 多媒体默认
  eCommunications(2)  = "默认通信设备"，Teams / Zoom / 微信语音 / 很多语音识别
                        软件用的是这一个
只设了前者没设后者，就会出现"有的软件能识别、有的不能"。

用法：
    python audio_route.py                 # 只看录音默认
    python audio_route.py render          # 看播放默认
    python audio_route.py set CABLE       # 把录音默认（三个角色）设成名字含 CABLE 的设备
"""
import ctypes
import sys
import winreg
from ctypes import POINTER, byref, c_int, c_void_p, c_wchar_p

ole32 = ctypes.oledll.ole32

CLSID_MMDeviceEnumerator = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMMDeviceEnumerator = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"

# 设置默认设备要用未公开的 IPolicyConfig（Vista 起一直没变过）
CLSID_PolicyConfigClient = "{870af99c-171d-4f9e-af0d-e63df40c2bc9}"
IID_IPolicyConfig = "{f8679f50-850a-41cf-9c72-430f290290c8}"
IID_IPolicyConfig_Win10 = "{568b9108-44bf-40b4-9006-86afe5b5a620}"

ROLES = {0: "默认设备 (eConsole)", 1: "多媒体默认 (eMultimedia)",
         2: "默认通信设备 (eCommunications)"}
FLOWS = {"capture": (1, "Capture", "录音"), "render": (0, "Render", "播放")}


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(g))
    return g


def _friendly(guid):
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\%s\%s\Properties"
    for flow_dir in ("Capture", "Render"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                key % (flow_dir, guid)) as k:
                return winreg.QueryValueEx(
                    k, "{a45c254e-df1c-4efd-8020-67d146a850e0},2")[0]
        except OSError:
            continue
    return "?"


def defaults(flow="capture"):
    """返回 {role: (端点ID, 友好名)}"""
    flow_id = FLOWS[flow][0]
    ole32.CoInitialize(None)
    p_enum = c_void_p()
    hr = ole32.CoCreateInstance(byref(_guid(CLSID_MMDeviceEnumerator)), None, 1,
                                byref(_guid(IID_IMMDeviceEnumerator)),
                                byref(p_enum))
    if hr != 0:
        raise OSError("CoCreateInstance 失败 hr=0x%08X" % (hr & 0xFFFFFFFF))

    vt = ctypes.cast(p_enum.value, POINTER(POINTER(c_void_p)))[0]
    # 裸 vtable 前 3 个是 IUnknown（QueryInterface/AddRef/Release），
    # 所以 GetDefaultAudioEndpoint 在索引 4，IMMDevice.GetId 在索引 5。
    get_default = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_int, c_int,
                                     POINTER(c_void_p))(vt[4])

    out = {}
    for role in (0, 1, 2):
        p_dev = c_void_p()
        if get_default(p_enum, flow_id, role, byref(p_dev)) != 0 or not p_dev:
            out[role] = ("", "")
            continue
        dvt = ctypes.cast(p_dev.value, POINTER(POINTER(c_void_p)))[0]
        get_id = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p,
                                    POINTER(c_wchar_p))(dvt[5])
        sid = c_wchar_p()
        get_id(p_dev, byref(sid))
        eid = sid.value or ""
        # 端点 ID 形如 {0.0.1.00000000}.{guid}，后半段就是注册表里的设备键名
        guid = eid.split("}.")[-1] if "}." in eid else ""
        out[role] = (eid, _friendly(guid) if guid else "")
    return out


def endpoints(flow="capture"):
    """列出所有"已启用"的端点：[(端点ID, 友好名, 声道数)]"""
    flow_id = FLOWS[flow][0]
    ole32.CoInitialize(None)
    p_enum = c_void_p()
    ole32.CoCreateInstance(byref(_guid(CLSID_MMDeviceEnumerator)), None, 1,
                           byref(_guid(IID_IMMDeviceEnumerator)), byref(p_enum))
    vt = ctypes.cast(p_enum.value, POINTER(POINTER(c_void_p)))[0]
    # EnumAudioEndpoints(dataFlow, stateMask, IMMDeviceCollection**)
    enum_ep = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_int, c_int,
                                 POINTER(c_void_p))(vt[3])
    p_coll = c_void_p()
    if enum_ep(p_enum, flow_id, 1, byref(p_coll)) != 0 or not p_coll:
        return []
    cvt = ctypes.cast(p_coll.value, POINTER(POINTER(c_void_p)))[0]
    get_count = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p,
                                   POINTER(ctypes.c_uint))(cvt[3])
    item = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, ctypes.c_uint,
                              POINTER(c_void_p))(cvt[4])
    n = ctypes.c_uint()
    get_count(p_coll, byref(n))
    out = []
    for i in range(n.value):
        p_dev = c_void_p()
        if item(p_coll, i, byref(p_dev)) != 0 or not p_dev:
            continue
        dvt = ctypes.cast(p_dev.value, POINTER(POINTER(c_void_p)))[0]
        get_id = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p,
                                    POINTER(c_wchar_p))(dvt[5])
        sid = c_wchar_p()
        get_id(p_dev, byref(sid))
        eid = sid.value or ""
        guid = eid.split("}.")[-1] if "}." in eid else ""
        out.append((eid, _friendly(guid) if guid else "?"))
    return out


def set_default(eid, role):
    """把某个端点设为指定角色的默认设备。返回 True 表示成功。"""
    ole32.CoInitialize(None)
    p_pc = c_void_p()
    last = 0
    for iid in (IID_IPolicyConfig, IID_IPolicyConfig_Win10):
        hr = ole32.CoCreateInstance(byref(_guid(CLSID_PolicyConfigClient)), None, 1,
                                    byref(_guid(iid)), byref(p_pc))
        if hr == 0 and p_pc:
            break
        last = hr
    if not p_pc:
        print("拿不到 IPolicyConfig hr=0x%08X" % (last & 0xFFFFFFFF))
        return False
    vt = ctypes.cast(p_pc.value, POINTER(POINTER(c_void_p)))[0]
    # SetDefaultEndpoint 在 IPolicyConfig 里是第 11 个方法（裸 vtable 索引 13）
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p,
                            c_int)(vt[13])
    return fn(p_pc, eid, role) == 0


def main():
    args = [a for a in sys.argv[1:]]
    flow = "capture"
    for a in args:
        if a.lower().startswith("render") or a.lower().startswith("play"):
            flow = "render"

    if args and args[0].lower() == "set":
        kw = (args[1] if len(args) > 1 else "CABLE").upper()
        hits = [e for e in endpoints(flow) if kw in e[1].upper()]
        if not hits:
            print("没找到名字含 %s 的%s端点。当前可用的有：" % (kw, FLOWS[flow][2]))
            for eid, name in endpoints(flow):
                print("   ", name)
            return 1
        eid, name = hits[0]
        print("目标：%s" % name)
        ok = True
        for role in (0, 1, 2):
            r = set_default(eid, role)
            ok = ok and r
            print("  %-32s %s" % (ROLES[role], "OK" if r else "失败"))
        return 0 if ok else 1

    d = defaults(flow)
    print("%s端点（%s）" % (FLOWS[flow][2], flow))
    for role in (0, 1, 2):
        eid, name = d[role]
        print("  %-32s : %s" % (ROLES[role], name or "(无)"))
        if eid:
            print("  %-32s   %s" % ("", eid))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
