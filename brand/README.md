# 品牌资产

## 两套标识，各有用途

主标是「蛇盘盾」，由手绘稿 v2.0 矢量化后做去鳞刺处理（形态学开运算 R=4）而来：
保留原构图，去掉蛇身两侧的细密尖刺，使放大后不再显"碎"。
它在 128px 以下仍会糊（构图元素多所致），因此配一个同源的简化标承担小尺寸。

| 用途 | 用哪个 | 尺寸范围 |
|---|---|---|
| 官网首屏、README 横幅、印刷、包装 | `logo-primary-*.png`（蛇盘盾，去刺版） | ≥ 128px |
| 超大印刷、需要手绘颗粒感时 | `logo-raw-1024.png`（保留鳞刺） | ≥ 512px |
| 导航栏、favicon、应用图标、托盘 | `out/icon-*.png`（盾 + 钥匙孔） | 16–96px |
| 单色印刷、烫金、深底反白 | `logo-mono-dark/light-*.png` | 按需 |

两者共享同一品牌红与「盾」这一母题，视觉上属于同一家族。

## 文件

```
brand/
├── icon.svg                 简化标的矢量源（盾 + 钥匙孔）
├── make_icons.py            生成 icon-*.png / .ico（Pillow，4x 超采样）
├── banner.html              README 横幅源，截 1280x320
├── og.html                  社交分享图源，截 1280x640
├── out/                     已导出的资产，直接取用
│   ├── icon-16 … 1024.png, icon.ico, favicon.ico
│   ├── logo-primary-48 … 1024.png   蛇盘盾主标（R=4 去鳞刺）
│   ├── logo-raw-1024.png            保留鳞刺的原始矢量化版
│   ├── logo-clean-r3 / r6.png       其它去刺档位（备选）
│   ├── logo-mono-dark-1024.png      单色深
│   └── logo-mono-light-1024.png     单色白
└── vector/                  主标的矢量化工程
    ├── src-v2.png           手绘原稿（唯一来源，勿改）
    ├── trace.js             位图 → SVG（potrace）
    ├── clean.js             去鳞刺（形态学开运算），输出 v2-clean-rN.svg
    ├── export.js            SVG → 多尺寸 PNG（resvg）
    ├── v2-trace.svg         未去刺的矢量源
    ├── v2-clean-r4.svg      主标矢量源（当前采用）
    └── compare.png          原稿与重构的对照图
```

重跑：

```bash
cd brand/vector && npm install        # 首次
node trace.js                          # 原稿 → v2-trace.svg
node clean.js 4                        # 去鳞刺 → v2-clean-r4.svg
node export.js                         # → out/logo-primary-*.png
cd .. && python make_icons.py          # 简化标与 ico
```

## 使用规范

**安全区**：四周留出图形宽度 8% 的空白，任何文字、边框不得进入。

**最小尺寸**：主标不低于 128px（或印刷 12mm）；低于此改用简化标。

**禁止**：
- 拉伸变形（只能等比缩放）
- 改配色（品牌红 `#e8556a` / 单色 `#16181d` / 反白 `#ffffff`，三选一）
- 加投影、描边、渐变、圆角底衬
- 与其它图形叠压
- 在花哨背景上直接使用（需垫纯色块或改用单色版）

**底色**：主标为透明底，可置于米白 `#f5f2e9`、白、或品牌红上；深色底用 `logo-mono-light`。

## 已知取舍

鳞刺已按 R=4 去除，卷草纹保留。实测：去刺改善的是大尺寸观感（不易显碎），
**并不改善小尺寸**——64px 下四档（原版 / R3 / R4 / R6）几乎无差别。
所以小尺寸依然必须换用简化标，这是构图决定的，不是处理手法能绕过的。

R=6 已试过并放弃：底部卷草被腐蚀成色块，蛇头明显变胖。
