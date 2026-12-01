"""阻断门面与频率控制。

真正的 OS 调用在 platform/ 里（Windows 用 SetTcpEntry，macOS 无等价物）。
这里只做转发，保证上层代码一行平台判断都不需要。

硬约束（不可协商）：
    只操作 TCP 连接表，**绝不终止或挂起进程**。
    禁止 TerminateProcess / NtSuspendProcess / psutil.Process.kill /
    .terminate / taskkill，由 tests/test_policy.py 静态扫描守住。
"""
from __future__ import annotations

import time

from .platform import current as _platform


def is_admin() -> bool:
    return _platform().is_admin()


def can_kill() -> bool:
    return _platform().can_kill()


def kill_connection(local: str, remote: str) -> tuple[bool, str]:
    """local/remote 形如 '192.168.1.5:54321'。返回 (成功, 说明)。"""
    return _platform().kill_connection(local, remote)


class RateLimiter:
    """同一个 (pid, 目标) 在窗口内只处理一次，避免打成死循环。"""

    def __init__(self, window: float = 15.0, max_keys: int = 512):
        self.window = window
        self.max_keys = max_keys
        self._last: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        last = self._last.get(key)
        if last is not None and now - last < self.window:
            return False
        if len(self._last) > self.max_keys:
            self._last.clear()
        self._last[key] = now
        return True
