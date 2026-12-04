#!/usr/bin/env python3
"""生成社交分享图与 README banner。

- og.png      1280x640   GitHub social preview / Open Graph
- banner.png  1280x320   README 顶部横幅
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from make_icons import draw_icon, shield_points

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"

BG = (245, 246, 248)
INK = (22, 24, 29)
INK2 = (74, 80, 88)
BRAND = (232, 93, 117)
LINE = (230, 232, 236)

F_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
F_REG = "C:/Windows/Fonts/msyh.ttc"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def watermark(img: Image.Image, box: tuple[int, int, int, int], alpha: int = 14):
    """右侧超大盾牌水印，用品牌色 + 低透明度，作为背景纹理。"""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, w, h = box
    k = w / 512
    pts = [(x0 + px * k, y0 + py * k) for px, py in shield_points(1)]
    d.polygon(pts, fill=(*BRAND, alpha))
    img.alpha_composite(layer)


def make_og() -> Image.Image:
    W, H = 1280, 640
    img = Image.new("RGBA", (W, H), (*BG, 255))
    watermark(img, (792, 44, 452, 452), alpha=16)

    icon = draw_icon(96).resize((96, 96), Image.LANCZOS)
    img.alpha_composite(icon, (80, 72))

    d = ImageDraw.Draw(img)
    d.text((196, 96), "Pyladon", font=font(F_BOLD, 38), fill=INK)
    d.text((196, 140), "Guard · 本地 AI 环境守卫", font=font(F_REG, 20), fill=INK2)

    # 主标题：两行，「当地人」用品牌色
    d.text((80, 236), "让每个账号，", font=font(F_BOLD, 62), fill=INK)
    x = 80
    y = 316
    for seg, color in (("都像", INK), ("当地人", BRAND), ("在用", INK)):
        d.text((x, y), seg, font=font(F_BOLD, 62), fill=color)
        x += d.textlength(seg, font=font(F_BOLD, 62))

    d.text((80, 424), "声明地区 · 时区语言 · 作息一致性 · 网卡级监测",
           font=font(F_REG, 24), fill=INK2)

    # 底栏
    d.line([(80, 520), (1200, 520)], fill=LINE, width=1)
    d.rounded_rectangle([80, 552, 128, 556], radius=2, fill=BRAND)
    d.text((144, 540), "pyladon.com", font=font(F_REG, 22), fill=INK2)
    right = "Claude Code · Codex · Gemini CLI"
    f_small = font(F_REG, 18)
    d.text((1200 - d.textlength(right, font=f_small), 542), right,
           font=f_small, fill=(150, 155, 163))
    return img


def make_banner() -> Image.Image:
    W, H = 1280, 320
    img = Image.new("RGBA", (W, H), (*BG, 255))
    watermark(img, (860, -30, 420, 420), alpha=14)

    icon = draw_icon(72).resize((72, 72), Image.LANCZOS)
    img.alpha_composite(icon, (64, 56))

    d = ImageDraw.Draw(img)
    d.text((152, 68), "Pyladon Guard", font=font(F_BOLD, 34), fill=INK)
    d.text((152, 112), "本地 AI 环境守卫 · 一站式防封", font=font(F_REG, 19), fill=INK2)

    d.text((64, 186), "先声明你在哪，再看环境像不像", font=font(F_BOLD, 34), fill=INK)
    d.text((64, 240), "Guard 诊断 · Airlock 隔离 · 数据不出本机",
           font=font(F_REG, 19), fill=INK2)
    return img


def main() -> int:
    OUT.mkdir(exist_ok=True)
    og = make_og()
    og.convert("RGB").save(OUT / "og.png", optimize=True)
    print("og.png", og.size)

    bn = make_banner()
    bn.convert("RGB").save(OUT / "banner.png", optimize=True)
    print("banner.png", bn.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
