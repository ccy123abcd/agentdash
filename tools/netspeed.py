"""直接调 Win32 GetIfTable2 取网卡计数，绕开 psutil。

为什么需要这个：psutil 的 net_io_counters 在 Windows 上是走 C 扩展调 GetIfTable2，
**调用期间不释放 GIL**。这台机器有 23 个网卡（其中 15 个 Hyper-V 虚拟交换机），
实测一次要 2.3 秒，等于每 4 秒就把整个进程冻住 2.3 秒 —— 音频回调、收包线程全被饿死，
听感就是麦克风"断断续续"。

ctypes 调 DLL 会释放 GIL，所以即使系统调用本身慢，其他线程也能照常跑。
"""

import ctypes
from ctypes import wintypes

# ---- 结构体定义（x64 下 MIB_IF_ROW2 应为 1352 字节）----

class NET_LUID(ctypes.Structure):
    _fields_ = [("Value", ctypes.c_ulonglong)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class MIB_IF_ROW2(ctypes.Structure):
    _fields_ = [
        ("InterfaceLuid", NET_LUID),
        ("InterfaceIndex", wintypes.ULONG),
        ("InterfaceGuid", GUID),
        ("Alias", wintypes.WCHAR * 257),
        ("Description", wintypes.WCHAR * 257),
        ("PhysicalAddressLength", wintypes.ULONG),
        ("PhysicalAddress", ctypes.c_ubyte * 32),
        ("PermanentPhysicalAddress", ctypes.c_ubyte * 32),
        ("Mtu", wintypes.ULONG),
        ("Type", ctypes.c_uint),
        ("TunnelType", ctypes.c_uint),
        ("MediaType", ctypes.c_uint),
        ("PhysicalMediaType", ctypes.c_uint),
        ("InterfaceAndOperStatusFlags", ctypes.c_ubyte),
        ("OperStatus", ctypes.c_uint),
        ("AdminStatus", ctypes.c_uint),
        ("MediaConnectState", ctypes.c_uint),
        ("NetworkGuid", GUID),
        ("ConnectionType", ctypes.c_uint),
        ("TransmitLinkSpeed", ctypes.c_ulonglong),
        ("ReceiveLinkSpeed", ctypes.c_ulonglong),
        ("InOctets", ctypes.c_ulonglong),
        ("InUcastPkts", ctypes.c_ulonglong),
        ("InNUcastPkts", ctypes.c_ulonglong),
        ("InDiscards", ctypes.c_ulonglong),
        ("InErrors", ctypes.c_ulonglong),
        ("InUnknownProtos", ctypes.c_ulonglong),
        ("InUcastOctets", ctypes.c_ulonglong),
        ("InMulticastOctets", ctypes.c_ulonglong),
        ("InBroadcastOctets", ctypes.c_ulonglong),
        ("OutOctets", ctypes.c_ulonglong),
        ("OutUcastPkts", ctypes.c_ulonglong),
        ("OutNUcastPkts", ctypes.c_ulonglong),
        ("OutDiscards", ctypes.c_ulonglong),
        ("OutErrors", ctypes.c_ulonglong),
        ("OutUcastOctets", ctypes.c_ulonglong),
        ("OutMulticastOctets", ctypes.c_ulonglong),
        ("OutBroadcastOctets", ctypes.c_ulonglong),
        ("OutQLen", ctypes.c_ulonglong),
    ]


class MIB_IF_TABLE2(ctypes.Structure):
    _fields_ = [("NumEntries", wintypes.ULONG),
                ("Table", MIB_IF_ROW2 * 1)]


_iphlp = ctypes.WinDLL("iphlpapi.dll")
_iphlp.GetIfTable2.argtypes = [ctypes.POINTER(ctypes.POINTER(MIB_IF_TABLE2))]
_iphlp.GetIfTable2.restype = wintypes.DWORD
_iphlp.FreeMibTable.argtypes = [ctypes.c_void_p]
_iphlp.FreeMibTable.restype = None


def counters():
    """返回 {网卡名: (收到字节, 发出字节)}。慢也只慢这一次系统调用，GIL 已释放。"""
    ptr = ctypes.POINTER(MIB_IF_TABLE2)()
    rc = _iphlp.GetIfTable2(ctypes.byref(ptr))
    if rc != 0:
        raise OSError("GetIfTable2 失败 rc=%d" % rc)
    try:
        n = ptr.contents.NumEntries
        base = ctypes.addressof(ptr.contents) + MIB_IF_TABLE2.Table.offset
        step = ctypes.sizeof(MIB_IF_ROW2)
        out = {}
        for i in range(n):
            row = MIB_IF_ROW2.from_address(base + i * step)
            out[row.Alias] = (int(row.InOctets), int(row.OutOctets))
        return out
    finally:
        _iphlp.FreeMibTable(ptr)


if __name__ == "__main__":
    import time
    print("MIB_IF_ROW2 大小 = %d 字节（x64 应为 1352）" % ctypes.sizeof(MIB_IF_ROW2))
    ts = []
    for i in range(5):
        t = time.time()
        c = counters()
        ts.append((time.time() - t) * 1000)
    print("GetIfTable2 耗时: " + " ".join("%.1fms" % v for v in ts))
    print("网卡数 %d" % len(c))
    for k in sorted(c):
        print("  %-40s in=%-14d out=%d" % (k, c[k][0], c[k][1]))
