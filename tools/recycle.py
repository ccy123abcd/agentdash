# -*- coding: utf-8 -*-
"""把指定路径送进 Windows 回收站（SHFileOperation + FOF_ALLOWUNDO）。

为什么不用别的：本机安全策略拦 .NET 的 Add-Type，也拦 COM 实例化；
命令行本身没有回收站命令。shell32 的 SHFileOperationW 是系统正规接口，
纯 ctypes 调用，不编译、不加载程序集、不实例化 COM。

为什么放进仓库（2026-12-03）：用户定「桌面只放最新版，老版本放回收站」，
每次都要现写一遍太蠢，固定下来。

用法：runtime/python/python.exe tools/recycle.py <路径1> [<路径2> ...]
退出码：0 成功；1 失败或被取消。
"""
import ctypes
import sys
from ctypes import wintypes

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def recycle(paths):
    # SHFileOperationW 要双 null 结尾的路径串
    src = "\0".join(paths) + "\0\0"
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = src
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc, bool(op.fAnyOperationsAborted)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("用法: python tools/recycle.py <路径> [<路径> ...]")
    rc, aborted = recycle(sys.argv[1:])
    print("SHFileOperation rc=%d aborted=%s" % (rc, aborted))
    sys.exit(0 if rc == 0 and not aborted else 1)
