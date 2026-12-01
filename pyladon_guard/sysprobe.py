"""系统级探测：DNS 配置（委托平台层）与公网回显 IP（纯 Python，跨平台）。

两者都是"慢变量"，各自带缓存，避免每轮都起子进程 / 发请求。
"""
from __future__ import annotations

import time
import urllib.request

from .platform import current as _platform

_ECHO_URLS = [
    "https://api.ipify.org",
    "https://ifconfig.me/ip",
    "https://ipinfo.io/ip",
]


def read_dns() -> dict[str, list[str]]:
    """返回 {接口别名: [DNS 服务器...]}。失败返回空字典，不抛异常。"""
    try:
        return _platform().read_dns()
    except Exception:
        return {}


class DnsCache:
    def __init__(self, ttl: float = 20.0):
        self.ttl = ttl
        self._at = 0.0
        self._val: dict[str, list[str]] = {}

    def get(self) -> dict[str, list[str]]:
        now = time.monotonic()
        if now - self._at > self.ttl:
            self._val = read_dns()
            self._at = now
        return self._val


def public_ip(timeout: float = 5.0) -> tuple[str | None, str]:
    """返回 (公网 IP, 命中的探针地址)。全部失败时 IP 为 None。"""
    for url in _ECHO_URLS:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "pyladon-guard/0.4"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                txt = resp.read(64).decode("utf-8", "ignore").strip()
            if txt and len(txt) <= 45 and not txt.startswith("<"):
                return txt, url
        except Exception:
            continue
    return None, ""


class IpCache:
    def __init__(self, ttl: float = 60.0):
        self.ttl = ttl
        self._at = 0.0
        self._val: tuple[str | None, str] = (None, "")

    def get(self) -> tuple[str | None, str]:
        now = time.monotonic()
        if now - self._at > self.ttl:
            self._val = public_ip()
            self._at = now
        return self._val
