#!/usr/bin/env python3
"""生成品牌图标（Pillow 绘制，不依赖 Chrome / ImageMagick）。

设计：品牌粉渐变圆角方块 + 白色实心盾，盾内镂空一个钥匙孔，透出底色。
选钥匙孔而不是「竖线 + 横线」：后者在视觉上会读成十字架，语义完全跑偏；
钥匙孔则直接指向「上锁 / 守卫」，且只有两个形状，16px 下仍然可辨。

用法：
    python brand/make_icons.py            # 生成到 brand/out/
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
SS = 4                      # 超采样倍数
BASE = 512                  # 设计坐标系

# 渐变三段：亮粉 → 品牌粉 → 深玫红
STOPS = [(0.0, (241, 122, 144)), (0.55, (232, 93, 117)), (1.0, (208, 64, 92))]


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(width: int, height: int) -> Image.Image:
    """竖直渐变，多画一倍宽后裁切，避免纯竖条太平。"""
    img = Image.new("RGB", (1, height))
    px = img.load()
    for y in range(height):
        t = y / max(1, height - 1)
        for i in range(len(STOPS) - 1):
            t0, c0 = STOPS[i]
            t1, c1 = STOPS[i + 1]
            if t0 <= t <= t1:
                px[0, y] = _lerp(c0, c1, (t - t0) / (t1 - t0))
                break
    return img.resize((width, height), Image.BILINEAR)


def _bezier(p0, p1, p2, p3, n=26):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def shield_points(scale: float) -> list[tuple[float, float]]:
    """512 坐标系里的盾牌轮廓，按 scale 放大。"""
    p = [
        (256, 92), (392, 148), (392, 266),
    ]
    p += _bezier((392, 266), (392, 344), (332, 404), (256, 432))
    p += _bezier((256, 432), (180, 404), (120, 344), (120, 266))
    p += [(120, 148), (256, 92)]
    return [(x * scale, y * scale) for x, y in p]


def draw_icon(size: int, compact: bool = False) -> Image.Image:
    """compact 用于 16/32px：钥匙孔整体加粗，否则缩小后颈和底会糊成一块。"""
    W = BASE * SS
    k = W / BASE

    base = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    rect_mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(rect_mask).rounded_rectangle(
        [0, 0, W - 1, W - 1], radius=round(118 * k), fill=255)
    base.paste(gradient(W, W).convert("RGBA"), (0, 0), rect_mask)

    img = base.copy()

    # 白色盾
    shield = Image.new("L", (W, W), 0)
    ImageDraw.Draw(shield).polygon(shield_points(k), fill=255)
    img.paste(Image.new("RGBA", (W, W), (255, 255, 255, 255)), (0, 0), shield)

    # 钥匙孔：把底色贴回去，等于镂空
    seam = Image.new("L", (W, W), 0)
    d = ImageDraw.Draw(seam)
    # 标准钥匙孔：圆 + 细颈 + 底部张开。颈只有 24，底张开到 44
    if compact:
        cx, cy, r = 256 * k, 236 * k, 52 * k
        neck, foot, bottom = 22 * k, 34 * k, 92 * k
    else:
        cx, cy, r = 256 * k, 238 * k, 40 * k
        neck, foot, bottom = 12 * k, 22 * k, 96 * k
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    d.polygon([(cx - neck, cy + r * 0.3), (cx - neck, cy + bottom - 24 * k),
               (cx - foot, cy + bottom), (cx + foot, cy + bottom),
               (cx + neck, cy + bottom - 24 * k), (cx + neck, cy + r * 0.3)], fill=255)
    # 只保留落在盾内部的像素，避免露出盾外
    seam = Image.composite(seam, Image.new("L", (W, W), 0), shield)
    img.paste(base, (0, 0), seam)

    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    sizes = [1024, 512, 256, 128, 64, 48, 32, 16]
    cache = {}
    for s in sizes:
        im = draw_icon(s, compact=s <= 32)
        cache[s] = im
        im.save(OUT / f"icon-{s}.png")
        print(f"icon-{s}.png", im.size)

    # Windows .ico：多尺寸打包
    cache[256].save(OUT / "icon.ico",
                    sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                           (64, 64), (128, 128), (256, 256)])
    print("icon.ico")

    # 网站 favicon（16/32/48）
    cache[64].save(OUT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print("favicon.ico")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
