"""通知与事件出口。

toast 走平台层（Windows=WinRT，macOS=osascript）；产品形态里由 Electron 壳
接管 Notification 更稳，这里的实现是独立运行时的兜底。

事件统一写进 Journal，绝不因为通知失败而影响阻断逻辑。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .platform import current as _platform


@dataclass
class Notifier:
    enabled: bool = True
    journal: object | None = None          # journal.Journal
    _last: dict[str, float] = field(default_factory=dict)

    def toast(self, title: str, body: str, *, key: str | None = None,
              cooldown: float = 60.0) -> bool:
        """同一个 key 在冷却期内只弹一次，避免刷屏。"""
        k = key or f"{title}|{body}"
        now = time.monotonic()
        if k in self._last and now - self._last[k] < cooldown:
            return False
        self._last[k] = now

        if not self.enabled:
            print(f"[toast:off] {title} — {body}")
            return False
        try:
            ok = _platform().notify(title, body)
        except Exception as e:                 # 通知失败不影响主流程
            print(f"[toast:fail] {e}")
            return False
        if not ok:
            print("[toast:fail] 平台通知未成功")
        return ok

    def event(self, kind: str, payload: dict) -> None:
        rec = {"kind": "event", "event": kind, **payload}
        if self.journal is not None:
            self.journal.write(rec)
        else:
            print(f"[event] {rec}")
