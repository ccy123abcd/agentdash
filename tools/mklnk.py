# -*- coding: utf-8 -*-
"""v0.52：生成 Windows 快捷方式（.lnk），不依赖 COM / 第三方库。

为什么自己写：本机安全策略拦 WScript.Shell 与 COM 实例化，pylnk3 又要装进
随包 runtime（会把分发体积带脏）。Shell Link 二进制格式是公开的，只需要
「目标 exe + 参数 + 工作目录 + 图标」这四样，手写足够，且可被 Windows 直接识别。

用法：
  python tools/mklnk.py --target <exe> --args "<参数>" --workdir <目录> \
                        --icon <ico> --name "显示名" --out "<路径>.lnk"

结构（MS-SHLLINK）：
  Header(76) + LinkInfo + StringData(NAME/WORKDIR/ARGS/ICON) + TerminalID
  LinkTargetIDList 省略，改由 LinkInfo 的 LocalBasePath 直接指向目标。
"""
import argparse
import struct
import sys


def _u(s):
    return s.encode("utf-16-le")


def _ansi(s):
    return s.encode("mbcs", "replace") + b"\x00"


def build_lnk(target, args, workdir, icon, name):
    # ---- LinkInfo ----
    vol_label = _ansi("")
    volume_id = struct.pack("<IIII", 0, 3, 0, 0x10) + vol_label   # 先占位 size
    volume_id = struct.pack("<IIII", len(volume_id), 3, 0, 0x10) + vol_label
    base = _ansi(target)
    suffix = _ansi("")

    header_len = 0x1C
    vol_off = header_len
    base_off = vol_off + len(volume_id)
    suffix_off = base_off + len(base)
    link_info_size = suffix_off + len(suffix)
    link_info = struct.pack("<IIIIIII", link_info_size, header_len, 1,
                            vol_off, base_off, 0, suffix_off)
    link_info += volume_id + base + suffix

    # ---- StringData ----
    def sdata(s):
        u = _u(s)
        return struct.pack("<H", len(s)) + u

    strings = sdata(name) + sdata(workdir) + sdata(args) + sdata(icon)

    # ---- Header ----
    flags = 0x00000002 | 0x00000004 | 0x00000010 | 0x00000020 | 0x00000040 | 0x00000080
    clsid = bytes.fromhex("0114020000000000C000000000000046")
    header = struct.pack("<I", 0x4C) + clsid
    header += struct.pack("<I", flags)
    header += struct.pack("<I", 0x20)          # FILE_ATTRIBUTE_ARCHIVE
    header += b"\x00" * 24                     # 三个 FILETIME
    header += struct.pack("<I", 0)             # FileSize
    header += struct.pack("<i", 0)             # IconIndex
    header += struct.pack("<I", 1)             # SW_SHOWNORMAL
    header += struct.pack("<H", 0)             # HotKey
    header += b"\x00" * 2 + b"\x00" * 8        # Reserved
    assert len(header) == 76, len(header)

    return header + link_info + strings + struct.pack("<I", 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--args", default="")
    ap.add_argument("--workdir", default="")
    ap.add_argument("--icon", default="")
    ap.add_argument("--name", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    blob = build_lnk(a.target, a.args, a.workdir, a.icon or a.target, a.name)
    with open(a.out, "wb") as f:
        f.write(blob)
    print("written", a.out, len(blob), "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
