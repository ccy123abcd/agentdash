"""生成托盘 / 安装器用的多尺寸 .ico。

为什么要自己画：托盘图标在 16×16 下只剩几个像素，必须针对小尺寸单独设计
（大图直接缩小会糊成一团）。所以这里每个尺寸按该尺寸的可用像素单独取舍，
而不是一张 256×256 缩下来。

两个已踩过的坑：
1. 用 LANCZOS 缩小时，白色压在蓝底上会产生**振铃**（描边内侧出现一圈亮边，
   看起来像发光的塑料玩具）。改用 BOX（面积平均）就干净了。
2. 小尺寸用"描边"画手机会让内部透出底色，16px 下变成空心方框，认不出来。
   小尺寸必须用**实心**。

用法：python tools/make_icon.py
产出：server/assets/tray.ico（含 16/20/24/32/48/64/128/256）
"""

import os

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "server", "assets", "tray.ico")

# 品牌色：蓝底白形。选蓝不选白，是为了在浅色和深色任务栏上都能看清
# （纯白图标在浅色任务栏上会消失，这是最常见的"图标不显示"投诉原因之一）。
BG = (47, 129, 247, 255)
FG = (255, 255, 255, 255)

SIZES = [16, 20, 24, 32, 48, 64, 128, 256]
SS = 8                      # 超采样倍数


def draw_icon(size: int) -> Image.Image:
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 底板：圆角方块
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=BG)

    # ---- 手机：一律实心 ----
    # 16px 下没有余量画声波，就只留手机本体，保证"一眼是个设备"
    bars = 0 if size <= 16 else (1 if size <= 24 else 3)

    # 有竖条时手机往左让位，没竖条时居中
    pw = int(s * (0.42 if bars == 0 else 0.34))
    ph = int(s * 0.60)
    px = int(s * (0.29 if bars == 0 else 0.17))
    py = (s - ph) // 2
    d.rounded_rectangle([px, py, px + pw, py + ph],
                        radius=int(pw * 0.28), fill=FG)

    # 听筒槽：用底色挖一个短横条，小尺寸下这一步能明显提升"这是手机"的辨识度
    if size >= 20:
        gx0 = px + int(pw * 0.30)
        gx1 = px + int(pw * 0.70)
        gy0 = py + int(ph * 0.11)
        gy1 = gy0 + max(2, int(ph * 0.045))
        d.rounded_rectangle([gx0, gy0, gx1, gy1], radius=(gy1 - gy0) // 2, fill=BG)

    # ---- 声波：由短到长的竖条 ----
    if bars:
        hh = ((0.26,), (0.40, 0.58), (0.24, 0.40, 0.56))[bars - 1]
        bw = int(s * (0.075 if bars == 1 else 0.058))
        xs = {1: (0.70,), 2: (0.64, 0.80), 3: (0.62, 0.76, 0.90)}[bars]
        for frac, xfrac in zip(hh, xs):
            half = int(s * frac / 2)
            cx = int(s * xfrac)
            d.rounded_rectangle([cx, s // 2 - half, cx + bw, s // 2 + half],
                                radius=bw // 2, fill=FG)

    return img.resize((size, size), Image.BOX)


def main():
    frames = [draw_icon(n) for n in SIZES]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    frames[-1].save(OUT, format="ICO",
                    sizes=[(n, n) for n in SIZES],
                    append_images=frames[:-1])
    print("wrote", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
