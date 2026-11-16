"""生成 PWA 安装图标（192 / 512），深色底 + 资源条图形"""
import os
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "icons")

BG = (13, 17, 23, 255)
EDGE = (48, 54, 61, 255)
ACCENT = (63, 185, 80, 255)
DIM = (88, 166, 255, 255)
GREY = (139, 148, 158, 255)


def make(size):
    S = 4  # 超采样倍数
    W = size * S
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 圆角底板
    pad = int(W * 0.055)
    r = int(W * 0.20)
    d.rounded_rectangle([pad, pad, W - pad, W - pad], radius=r, fill=BG, outline=EDGE,
                        width=max(2, int(W * 0.008)))

    # 内圈细描边（呼吸感）
    pad2 = int(W * 0.135)
    d.rounded_rectangle([pad2, pad2, W - pad2, W - pad2], radius=int(W * 0.115),
                        outline=(35, 42, 51, 255), width=max(2, int(W * 0.006)))

    # 四根资源条：底部对齐
    bars = [0.34, 0.62, 0.46, 0.80]
    colors = [DIM, ACCENT, DIM, ACCENT]
    bw = int(W * 0.075)
    gap = int(W * 0.055)
    total = len(bars) * bw + (len(bars) - 1) * gap
    x = (W - total) // 2
    base_y = int(W * 0.70)
    top_y = int(W * 0.31)
    full = base_y - top_y
    for h, c in zip(bars, colors):
        bh = int(full * h)
        d.rounded_rectangle([x, base_y - bh, x + bw, base_y], radius=bw // 2, fill=c)
        x += bw + gap

    # 底部基线
    d.rounded_rectangle([int(W * 0.245), base_y + int(W * 0.035), int(W * 0.755), base_y + int(W * 0.045)],
                        radius=int(W * 0.006), fill=GREY)

    return img.resize((size, size), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
for s in (192, 512):
    p = os.path.join(OUT, f"app-{s}.png")
    make(s).save(p, "PNG", optimize=True)
    print("written", p, os.path.getsize(p), "bytes")
