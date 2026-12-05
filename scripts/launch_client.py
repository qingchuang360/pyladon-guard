#!/usr/bin/env python3
"""启动桌面客户端（打包版）。

为什么不用 `electron.exe desktop` 直接跑源码：
开发模式下任务栏图标由 electron.exe 自身决定，改 assets/icon.ico 只影响窗口与托盘，
任务栏永远是 Electron 的默认图标。只有运行打包后的 Pyladon Guard.exe 才会带上品牌图标。

所以这里：找最近一次构建 → 源码有更新就重建 → 启动该 exe。
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
EXE_NAME = "Pyladon Guard.exe"

# 这些文件变了就需要重新构建（main/preload 进 asar，webui 与 icon 是 extraResources）
WATCH = [
    DESKTOP / "main.js",
    DESKTOP / "preload.js",
    DESKTOP / "assets" / "icon.ico",
    DESKTOP / "assets" / "icon.png",
    ROOT / "webui" / "index.html",
]


def latest_build() -> Path | None:
    hits = glob.glob(str(DESKTOP / "out*" / "win-unpacked" / EXE_NAME))
    return Path(max(hits, key=os.path.getmtime)) if hits else None


def needs_build(exe: Path | None) -> bool:
    if exe is None or not exe.exists():
        return True
    built = exe.stat().st_mtime
    for f in WATCH:
        if f.exists() and f.stat().st_mtime > built:
            return True
    return False


def build() -> Path | None:
    node = shutil.which("node") or "node"
    out = f"out{int(time.time())}"
    print(f"  [*] 客户端需重新构建（{out}），约 40 秒…")
    cmd = [node, "node_modules/electron-builder/cli.js",
           "--win", "dir", "--x64", f"-c.directories.output={out}"]
    r = subprocess.run(cmd, cwd=DESKTOP)
    if r.returncode != 0:
        print("  [!] 构建失败，详见上方输出")
        return None
    return latest_build()


def main() -> int:
    exe = latest_build()
    if needs_build(exe):
        exe = build()
    if exe is None or not exe.exists():
        print("  [!] 没有可用的客户端，请先在 desktop 目录执行 npm install")
        return 1

    print(f"  [*] 启动客户端：{exe.relative_to(ROOT)}")
    print("      关窗后仍在托盘运行，右键托盘可退出")
    print()
    # 独立进程启动，关掉这个控制台也不影响客户端
    DETACHED = 0x00000008 | 0x00000200
    subprocess.Popen([str(exe)], cwd=str(ROOT), close_fds=True,
                     creationflags=DETACHED)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
