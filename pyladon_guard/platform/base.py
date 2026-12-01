"""平台抽象：所有 OS 相关的读写都收敛到这里。

产品逻辑（判定、状态机、网关）一行 OS API 都不该直接碰。
新增平台只需实现本模块的接口，其余代码不动。
"""
from __future__ import annotations

import os
from abc import ABC
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ProxyState:
    """系统代理的抽象描述，两个平台共用。"""
    enabled: bool = False
    server: str | None = None
    host: str | None = None
    port: int | None = None
    pac_url: str | None = None
    bypass: str = ""
    raw: dict = field(default_factory=dict)


def parse_proxy_server(server: str | None) -> tuple[str | None, int | None]:
    """把各家五花八门的代理串拆成 (host, port)。

    兼容：127.0.0.1:7890 / http://127.0.0.1:12334 / http=a:1;https=b:2
    """
    if not server:
        return None, None
    candidate = server
    if "=" in server:
        parts = dict(p.split("=", 1) for p in server.split(";") if "=" in p)
        candidate = parts.get("https") or parts.get("http") or server
    candidate = candidate.split("://")[-1].split("/")[0]
    if ":" in candidate:
        host, _, port = candidate.rpartition(":")
        try:
            return host, int(port)
        except ValueError:
            return host, None
    return candidate, None


class Platform(ABC):
    """默认实现是"什么都不支持"，子类只覆盖自己能做到的。"""

    name = "null"

    # ---------- 路径 ----------
    def app_dir(self) -> Path:
        return Path(os.path.expanduser("~")) / ".pyladon"

    # ---------- 网络状态 ----------
    def read_proxy(self) -> ProxyState:
        return ProxyState()

    def read_dns(self) -> dict[str, list[str]]:
        return {}

    # ---------- 连接控制 ----------
    def can_kill(self) -> bool:
        """能否精准删掉单条 TCP 连接。"""
        return False

    def kill_connection(self, local: str, remote: str) -> tuple[bool, str]:
        return False, f"{self.name} 不支持断开单条连接"

    def is_admin(self) -> bool:
        return True

    # ---------- 杂项 ----------
    def notify(self, title: str, body: str) -> bool:
        return False

    def no_window(self) -> int:
        """子进程不弹窗的 creationflags。"""
        return 0

    def env_hint(self, base_url: str) -> tuple[str, str]:
        """给用户看的"怎么设置环境变量"。"""
        return (f"export ANTHROPIC_BASE_URL={base_url}",
                f"export ANTHROPIC_BASE_URL={base_url}")
