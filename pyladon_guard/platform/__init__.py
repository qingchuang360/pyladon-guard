"""平台选择。默认按运行环境挑，测试可显式注入。"""
from __future__ import annotations

import sys

from .base import Platform, ProxyState, parse_proxy_server

__all__ = ["Platform", "ProxyState", "parse_proxy_server",
           "current", "set_platform"]

_instance: Platform | None = None


def current() -> Platform:
    global _instance
    if _instance is not None:
        return _instance
    if sys.platform.startswith("win"):
        from .windows import WindowsPlatform
        _instance = WindowsPlatform()
    elif sys.platform == "darwin":
        from .macos import MacOSPlatform
        _instance = MacOSPlatform()
    else:
        from .null import NullPlatform
        _instance = NullPlatform()
    return _instance


def set_platform(p: Platform | None) -> None:
    """测试用：注入替身，传 None 恢复自动选择。"""
    global _instance
    _instance = p
