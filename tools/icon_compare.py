"""托盘图标候选对比：按真实 16px 渲染后放大，看哪个在任务栏上最清楚。

只用来做设计决策，不进产品。
"""

import os

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tools", "_icon_compare.png")

STATES = [("ok", (63, 185, 80)), ("part", (210, 153, 34)), ("off", (248, 81, 73))]
DARK = (32, 32, 32)
LIGHT = (243, 243, 243)
SS = 8


def _canvas(size, bg=None):
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    if bg:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, size * SS - 1, size * SS - 1],
                            radius=int(size * SS * 0.22), fill=bg + (255,))
    return img, ImageDraw.Draw(img)


def cand_a(rgb, size):
    """原版红绿灯：深色环 + 彩色实心圆。"""
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, s - 1, s - 1], fill=(22, 27, 34, 255))
    pad = int(s * 0.14)
    d.ellipse([pad, pad, s - 1 - pad, s - 1 - pad], fill=rgb + (255,))
    return img.resize((size, size), Image.BOX)


def cand_b(rgb, size):
    """纯色圆角方块：去掉白手机，颜色占满。"""
    img, d = _canvas(size, rgb)
    return img.resize((size, size), Image.BOX)


def cand_a2(rgb, size):
    """实心圆 + 同色系深一点的描边（不用黑色，浅色任务栏上不抢戏）。"""
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    dark = tuple(max(0, int(v * 0.55)) for v in rgb)
    d.ellipse([0, 0, s - 1, s - 1], fill=dark + (255,))
    ring = max(2, int(s * 0.07))
    d.ellipse([ring, ring, s - 1 - ring, s - 1 - ring], fill=rgb + (255,))
    return img.resize((size, size), Image.BOX)


def cand_c(rgb, size):
    """彩色手机剪影：无底板，手机本身填状态色。"""
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pw, ph = int(s * 0.56), int(s * 0.88)
    px, py = (s - pw) // 2, (s - ph) // 2
    d.rounded_rectangle([px, py, px + pw, py + ph],
                        radius=int(pw * 0.30), fill=rgb + (255,))
    if size >= 20:
        gx0, gx1 = px + int(pw * 0.28), px + int(pw * 0.72)
        gy0 = py + int(ph * 0.08)
        gy1 = gy0 + max(2, int(ph * 0.04))
        d.rounded_rectangle([gx0, gy0, gx1, gy1],
                            radius=(gy1 - gy0) // 2, fill=(0, 0, 0, 0))
    return img.resize((size, size), Image.BOX)


def cand_d(rgb, size):
    """当前版本：彩色圆角方块 + 白手机。"""
    img, d = _canvas(size, rgb)
    s = size * SS
    pw, ph = int(s * 0.34), int(s * 0.60)
    px, py = int(s * 0.17), (s - ph) // 2
    d.rounded_rectangle([px, py, px + pw, py + ph],
                        radius=int(pw * 0.28), fill=(255, 255, 255, 255))
    if size >= 20:
        gx0, gx1 = px + int(pw * 0.30), px + int(pw * 0.70)
        gy0 = py + int(ph * 0.11)
        gy1 = gy0 + max(2, int(ph * 0.045))
        d.rounded_rectangle([gx0, gy0, gx1, gy1],
                            radius=(gy1 - gy0) // 2, fill=rgb + (255,))
    return img.resize((size, size), Image.BOX)


CANDS = [
    ("A 原版红绿灯（黑环+实心圆）", cand_a),
    ("A2 实心圆+同色深描边", cand_a2),
    ("B 纯色圆角方块", cand_b),
    ("C 彩色手机剪影（无底板）", cand_c),
    ("D 当前版（彩色方块+白手机）", cand_d),
]

CELL, GAP, PAD = 128, 14, 18
COLS = len(STATES) * 2
W = PAD * 2 + 210 + COLS * CELL + (COLS - 1) * GAP
H = PAD * 2 + len(CANDS) * CELL + (len(CANDS) - 1) * GAP

sheet = Image.new("RGB", (W, H), (250, 250, 250))
sd = ImageDraw.Draw(sheet)
try:
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 19)
except Exception:
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 19)
    except Exception:
        font = ImageFont.load_default()

for r, (name, fn) in enumerate(CANDS):
    y = PAD + r * (CELL + GAP)
    sd.text((PAD, y + CELL // 2 - 10), name, fill=(20, 20, 20), font=font)
    x = PAD + 210
    for c, (key, rgb) in enumerate(STATES * 2):
        bg = DARK if c < len(STATES) else LIGHT
        sd.rectangle([x, y, x + CELL - 1, y + CELL - 1], fill=bg)
        ic = fn(rgb, 16).resize((CELL - 24, CELL - 24), Image.NEAREST)
        sheet.paste(ic, (x + 12, y + 12), ic)
        x += CELL + GAP

sheet.save(OUT)
print("wrote", OUT, sheet.size)
