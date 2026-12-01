"""其它平台（Linux 等）的占位实现。

Linux 要补齐三处：读代理（环境变量 / gsettings）、读 DNS（/etc/resolv.conf）、
断连接（ss -K，需 root）。补齐前先返回"不支持"，让上层降级而不是报错。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .base import Platform, ProxyState


class NullPlatform(Platform):
    name = sys.platform

    def app_dir(self) -> Path:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        return Path(base) / "pyladon"

    def read_proxy(self) -> ProxyState:
        """Linux 上常见的是环境变量代理，能读就先读这一段。"""
        st = ProxyState()
        server = (os.environ.get("HTTPS_PROXY")
                  or os.environ.get("https_proxy")
                  or os.environ.get("HTTP_PROXY")
                  or os.environ.get("http_proxy"))
        if server:
            from .base import parse_proxy_server
            st.enabled = True
            st.server = server
            st.host, st.port = parse_proxy_server(server)
            st.raw = {"source": "env"}
        return st

    def is_admin(self) -> bool:
        try:
            return os.geteuid() == 0
        except AttributeError:
            return False

    def notify(self, title: str, body: str) -> bool:
        try:
            r = subprocess.run(["notify-send", title, body],
                               capture_output=True, timeout=5)
            return r.returncode == 0
        except (subprocess.SubprocessError, OSError):
            return False
