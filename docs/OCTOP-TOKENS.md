# Octop 设计令牌：从源码提取，不靠截图猜

> 提取时间：2026-11-27 · 源头：`TencentCloud/Octop` @ main
> 产物：`docs/octop-theme/theme-vars.css`（33,580 B）· `docs/octop-theme/layout.css`（21,197 B）
> 这两个文件是**官方原文件，未做任何改动**，由 `pyladon-desktop.html` 直接 `<link>` 引用。

## 1. 证据来源

| 用途 | 仓库路径 | 提取到的内容 |
|---|---|---|
| 颜色 / 圆角 / 阴影 / 侧栏 | `dashboard/src/styles/theme-vars.css` | `--fn-*` 全套 CSS 变量，含 8 套 palette 与明暗两套模式 |
| 基础排版 | `dashboard/src/styles/layout.css` | `html/body` 的字体栈、`.page-container`、侧栏与头部尺寸 |
| 组件尺寸 | `dashboard/src/App.tsx` 的 `ConfigProvider.token` | `borderRadius: 10`；移动端才覆盖 `fontSize: 15`，桌面端用 antd 默认 **14px**；`controlHeight: 32` |

## 2. 关键取值（light / rose，即默认主题）

| 项 | 值 | 变量 |
|---|---|---|
| 画布底色 | `#f5f6f8` | `--fn-bg-layout` |
| 容器 / 卡片 | `#ffffff` | `--fn-bg-container` |
| 侧栏底色 | `#ffffff` | `--fn-sidebar-bg` |
| 侧栏右边界 | `#ebebeb` | `--fn-sidebar-border` |
| 侧栏宽度 | **240px** | `--fn-sidebar-width` |
| 头部高度 | **56px** | `--fn-header-height` |
| 主文字 | `#111827` | `--fn-text-primary` |
| 次要文字 | `#4b5563` | `--fn-text-secondary` |
| 三级文字 | `#9ca3af` | `--fn-text-tertiary` |
| 四级文字 | `#d1d5db` | `--fn-text-quaternary` |
| 描边 | `#e5e7eb` | `--fn-border-primary` |
| 次级描边 | `#f3f4f6` | `--fn-border-secondary` |
| 品牌色 | **`#e85d75`**（Elegant Rose） | `--fn-color-brand` |
| 品牌 hover | `#d14a62` | `--fn-color-brand-hover` |
| 品牌浅底 | `#fde8ec` | `--fn-color-brand-light` |
| 选中态底色 | `#fde8ec` | `--fn-sidebar-item-active-bg` |
| 选中态文字 | `#e85d75` | `--fn-sidebar-item-active-text` |
| 悬停底色 | `#f5f5f5` | `--fn-sidebar-item-hover` |
| 分组标题 | `#b0b5be` | `--fn-sidebar-group-text` |
| 成功 | `#10b981` | `--fn-color-success` |
| 警告 | `#f59e0b` / 文字 `#d97706` | `--fn-color-warning` / `--fn-color-warning-text` |
| 危险 | `#ef4444` | `--fn-color-danger` |
| 圆角 | 5 / 8 / 12 / 18 / full | `--fn-radius-sm|md|lg|xl|full` |
| 阴影 xs | `0 1px 2px rgba(0,0,0,.04)` | `--fn-shadow-xs` |
| 字体栈 | `-apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", "Noto Sans SC", sans-serif` | `layout.css` 的 `html,body` |

## 3. 组件换算（antd → 本项目）

| 组件 | 规则 |
|---|---|
| 侧栏菜单项 | 高 36，圆角 10，左内边距 12，间距 10；选中 = `--fn-sidebar-item-active-bg` + `--fn-sidebar-item-active-text` |
| 分组标题 | 12px，`--fn-sidebar-group-text`，上内边距 14 |
| 卡片 | 圆角 `--fn-radius-lg`(12)，1px `--fn-border-primary`，阴影 `--fn-shadow-xs` |
| 卡片头 | 内边距 `12px 16px`，下边界 `--fn-border-secondary` |
| 主按钮 | 背景 `--fn-color-brand`，白字，圆角 10，阴影 `--fn-shadow-brand` |
| 次按钮 | 白底 + `--fn-border-primary`，hover 时描边与文字转品牌色 |
| 标签 | 圆角 `--fn-radius-sm`(5)，浅底 + 同色描边，12px |
| 表格表头 | 12px / 500 / `--fn-text-tertiary` / 底色 `--fn-bg-secondary` |
| 表格单元 | 13px / `--fn-text-secondary`，行分隔 `--fn-border-secondary` |

## 4. 自检方式

```bash
# 页面里除关闭按钮的 Windows 红以外，不应出现任何硬编码色值
grep -oE "#[0-9A-Fa-f]{6}" docs/pyladon-desktop.html | sort -u
# → 只剩 #E81123（Windows 关闭按钮 hover，系统色，不属于设计系统）
```

当前统计：`var(--fn-*)` 引用 **135 处**，硬编码色值 **1 处**（`#E81123`）。
