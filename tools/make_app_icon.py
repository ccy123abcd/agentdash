#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成桌面 / 安装器用的 AgentDash 应用图标（dashboard/agent.ico）。

品牌口径对齐手机 APK 图标与看板 PWA 图标：深色圆角底板 + 蓝绿资源条。
小尺寸单独取舍（16/20/24 用 3 根粗条，32 以上用 4 根条），超采样后 BOX 缩小，
避免小图标糊成一团或出现描边振铃。

产出：dashboard/agent.ico（16/20/24/32/48/64/128/256 多尺寸）。
用法：runtime/python/python.exe tools/make_app_icon.py
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dashboard", "agent.ico")

BG = (13, 17, 23, 255)       # #0d1117 看板底色
EDGE = (48, 54, 61, 255)     # #30363d 边框
BLUE = (88, 166, 255, 255)   # #58a6ff
GREEN = (63, 185, 80, 255)   # #3fb950
GREY = (139, 148, 158, 255)  # #8b949e 基线

SIZES = [16, 20, 24, 32, 48, 64, 128, 256]
SS = 8


def draw_icon(size: int) -> Image.Image:
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 圆角底板 + 细边框
    pad = int(s * 0.04)
    radius = int(s * 0.22)
    edge_w = max(2, int(s * 0.018))
    d.rounded_rectangle([pad, pad, s - 1 - pad, s - 1 - pad], radius=radius,
                        fill=BG, outline=EDGE, width=edge_w)

    # 小尺寸 3 根粗条，大尺寸 4 根细条（与 APK/PWA 图标一致）
    if size <= 24:
        bars = [0.46, 0.78, 0.58]
        colors = [BLUE, GREEN, BLUE]
        bw = int(s * 0.135)
        gap = int(s * 0.075)
    else:
        bars = [0.34, 0.62, 0.46, 0.80]
        colors = [BLUE, GREEN, BLUE, GREEN]
        bw = int(s * 0.085)
        gap = int(s * 0.060)

    total = len(bars) * bw + (len(bars) - 1) * gap
    x = (s - total) // 2
    base_y = int(s * 0.72)
    top_y = int(s * 0.27)
    full = base_y - top_y
    for h, c in zip(bars, colors):
        bh = max(bw, int(full * h))
        d.rounded_rectangle([x, base_y - bh, x + bw, base_y],
                            radius=bw // 2, fill=c)
        x += bw + gap

    # 基线：太小就不画，避免糊掉
    if size >= 32:
        ly = base_y + int(s * 0.055)
        d.rounded_rectangle([int(s * 0.23), ly, int(s * 0.77), ly + max(2, int(s * 0.018))],
                            radius=max(1, int(s * 0.009)), fill=GREY)

    return img.resize((size, size), Image.BOX)


def main():
    frames = [draw_icon(n) for n in SIZES]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    frames[-1].save(OUT, format="ICO", sizes=[(n, n) for n in SIZES],
                    append_images=frames[:-1])
    print("wrote", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
