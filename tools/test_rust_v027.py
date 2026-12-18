#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.27 闸门：托盘/快捷方式换用设计稿新图标。

验证：
  1) 设计源图 dashboard/agent-icon.png 存在且是 512x512 RGBA；
  2) make_app_icon.py 优先读源图生成 ico（保留 SIZES 定义）；
  3) dashboard/agent.ico 是多尺寸（16..256）且 256 帧中心为绿色（新图摄像头中心），
     不是旧的深色资源条图标；
  4) Rust 托盘仍优先加载 dashboard/agent.ico，快捷方式脚本使用同一图标；
  5) 打包脚本仍带 dashboard/agent.ico。
"""
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "dashboard", "agent-icon.png")
ICON = os.path.join(ROOT, "dashboard", "agent.ico")
GEN = os.path.join(ROOT, "tools", "make_app_icon.py")
TRAY = os.path.join(ROOT, "rust", "src", "tray.rs")
SC = os.path.join(ROOT, "rust", "tools", "make_shortcuts.bat")
PKG = os.path.join(ROOT, "rust", "tools", "package_rust.py")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def main():
    global OK, FAIL
    print("== r0.27 tray icon gate ==")
    check("设计源图存在", os.path.isfile(SRC))
    im = Image.open(SRC)
    check("源图是 512x512 RGBA", im.size == (512, 512) and im.mode == "RGBA",
          (im.size, im.mode))

    gen = open(GEN, encoding="utf-8").read()
    check("生成脚本优先读取源图", "agent-icon.png" in gen and "SRC" in gen
          and "frames_from_source" in gen)
    check("保留多尺寸定义", "SIZES = [16, 20, 24, 32, 48, 64, 128, 256]" in gen)

    ico = Image.open(ICON)
    sizes = sorted(ico.ico.sizes())
    check("agent.ico 8 帧且覆盖 16~256", len(sizes) == 8
          and (16, 16) in sizes and (256, 256) in sizes, sizes)
    ico2 = Image.open(ICON)
    ico2.size = (256, 256)
    ico2.load()
    r, g, b, a = ico2.getpixel((128, 128))
    check("256 帧中心是绿色摄像头（新图）", g > 150 and g > r and g > b, (r, g, b, a))

    tray = open(TRAY, encoding="utf-8").read()
    check("托盘优先加载 dashboard/agent.ico",
          'root.join("dashboard").join("agent.ico")' in tray)
    sc = open(SC, encoding="utf-8").read()
    check("快捷方式使用 agent.ico", "agent.ico" in sc)
    pkg = open(PKG, encoding="utf-8").read()
    check("打包仍带 dashboard/agent.ico", '"qr_zh.png", "qr_en.png", "agent.ico"' in pkg)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
