#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成桌面 / 安装器用的 AgentDash 应用图标（dashboard/agent.ico）。

优先使用仓库里的设计源图 dashboard/agent-icon.png（512x512 RGBA），
按 16/20/24/32/48/64/128/256 多尺寸 LANCZOS 缩放生成 ico；
源图不存在时退回旧的程序化绘制（深色圆角底板 + 蓝绿资源条）。

产出：dashboard/agent.ico（16/20/24/32/48/64/128/256 多尺寸）。
用法：runtime/python/python.exe tools/make_app_icon.py
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dashboard", "agent.ico")
SRC = os.path.join(ROOT, "dashboard", "agent-icon.png")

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


def frames_from_source():
    """从设计源图生成多尺寸帧；源图缺失时返回 None 走旧绘制。"""
    if not os.path.isfile(SRC):
        return None
    im = Image.open(SRC).convert("RGBA")
    return [im.resize((n, n), Image.LANCZOS) for n in SIZES]


def main():
    frames = frames_from_source()
    src_note = "source"
    if frames is None:
        frames = [draw_icon(n) for n in SIZES]
        src_note = "procedural"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    frames[-1].save(OUT, format="ICO", sizes=[(n, n) for n in SIZES],
                    append_images=frames[:-1])
    print("wrote", OUT, os.path.getsize(OUT), "bytes", "(" + src_note + ")")


if __name__ == "__main__":
    main()
