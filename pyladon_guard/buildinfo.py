"""构建标识：区分"跑的是源码"还是"跑的是打包快照"。

打包产物是冻结副本，改源码不会自动生效。这个模块把「什么时候、哪一版」
打到横幅上，用户一眼就能看出手上这个 exe 是不是旧的。
"""
from __future__ import annotations

import hashlib
import sys
from datetime import datetime
from pathlib import Path

from . import __version__


def _webui() -> Path:
    return Path(__file__).resolve().parent.parent / "webui" / "index.html"


def info() -> dict:
    """返回 {mode, rev, built, version, path}。"""
    frozen = bool(getattr(sys, "frozen", False))
    out = {"version": __version__, "mode": "frozen" if frozen else "source",
           "rev": "", "built": "", "path": ""}

    if frozen:
        exe = Path(sys.executable)
        out["path"] = str(exe)
        try:
            ts = exe.stat().st_mtime
            out["built"] = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        except OSError:
            pass
        # 冻结后拿不到 .py 源码，用可执行文件大小做粗略指纹
        try:
            out["rev"] = f"{exe.stat().st_size // 1024}k"
        except OSError:
            pass
        return out

    files = sorted(Path(__file__).resolve().parent.glob("*.py"))
    h = hashlib.sha1()
    newest = 0.0
    for p in files:
        try:
            data = p.read_bytes()
            h.update(p.name.encode())
            h.update(data)
            newest = max(newest, p.stat().st_mtime)
        except OSError:
            continue
    w = _webui()
    if w.exists():
        try:
            h.update(w.read_bytes())
            newest = max(newest, w.stat().st_mtime)
        except OSError:
            pass

    out["rev"] = h.hexdigest()[:7]
    out["path"] = str(Path(__file__).resolve().parent.parent)
    if newest:
        out["built"] = datetime.fromtimestamp(newest).strftime("%Y-%m-%d %H:%M")
    return out


def line() -> str:
    i = info()
    if i["mode"] == "frozen":
        return f"{i['version']} · 打包版 {i['built']}（{i['rev']}）"
    return f"{i['version']} · 源码 {i['rev']} · {i['built']}"
