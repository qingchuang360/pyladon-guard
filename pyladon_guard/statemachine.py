"""进程级状态机：NORMAL → WATCH → TRIPPED → HALF_OPEN

升级规则：窗口内累计 N 次泄露 → 冻结该主体至**当晚 23:59:59**。
用户可以解除，但界面文案要明确"不建议在风险未排除前解除"。
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class State(str, Enum):
    NORMAL = "NORMAL"
    WATCH = "WATCH"
    TRIPPED = "TRIPPED"
    HALF_OPEN = "HALF_OPEN"


def end_of_day(now: float | None = None) -> float:
    lt = time.localtime(now if now is not None else time.time())
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 23, 59, 59, 0, 0, -1))


@dataclass
class Subject:
    key: str
    name: str
    state: State = State.NORMAL
    events: list[float] = field(default_factory=list)
    blocks: int = 0
    tripped_until: float = 0.0
    reason: str = ""

    def window_count(self, now: float, window: float) -> int:
        return sum(1 for t in self.events if now - t <= window)

    def to_dict(self) -> dict:
        return {
            "key": self.key, "name": self.name, "state": self.state.value,
            "events": self.events[-16:], "blocks": self.blocks,
            "tripped_until": self.tripped_until, "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Subject":
        return cls(
            key=d["key"], name=d.get("name", ""),
            state=State(d.get("state", "NORMAL")),
            events=list(d.get("events") or []),
            blocks=int(d.get("blocks") or 0),
            tripped_until=float(d.get("tripped_until") or 0),
            reason=d.get("reason") or "",
        )


@dataclass
class Transition:
    subject: Subject
    changed: bool = False
    just_tripped: bool = False
    just_released: bool = False


class Machine:
    def __init__(self, path: Path | None = None, *, window: float = 15.0,
                 threshold: int = 5, clock=time.time):
        self.path = Path(path) if path else None
        self.window = window
        self.threshold = max(1, threshold)
        self.clock = clock
        self.subjects: dict[str, Subject] = {}
        # 网关线程每个请求都会读 tripped()，检测线程在写；不加锁会撞
        # RuntimeError: dictionary changed size during iteration
        self._lock = threading.RLock()
        self.load()

    # ---------- 存取 ----------
    def get(self, key: str, name: str = "") -> Subject:
        with self._lock:
            return self._get(key, name)

    def _get(self, key: str, name: str = "") -> Subject:
        s = self.subjects.get(key)
        if s is None:
            s = Subject(key=key, name=name or key)
            self.subjects[key] = s
        elif name:
            s.name = name
        return s

    def load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for d in data.get("subjects", []):
                s = Subject.from_dict(d)
                self.subjects[s.key] = s
        except (OSError, ValueError, KeyError):
            pass

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(
                {"subjects": [s.to_dict() for s in self.subjects.values()]},
                ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    # ---------- 状态迁移 ----------
    def _trip(self, s: Subject, now: float, reason: str) -> Transition:
        s.state = State.TRIPPED
        s.tripped_until = end_of_day(now)
        s.reason = reason
        s.events.clear()
        self.save()
        return Transition(s, changed=True, just_tripped=True)

    def on_leak(self, key: str, name: str, reason: str,
                now: float | None = None) -> Transition:
        with self._lock:
            return self._on_leak(key, name, reason, now)

    def _on_leak(self, key: str, name: str, reason: str,
                 now: float | None = None) -> Transition:
        now = self.clock() if now is None else now
        s = self._get(key, name)

        if s.state == State.TRIPPED:
            if now < s.tripped_until:
                return Transition(s)            # 冻结期内，继续拦
            # 冻结到期 → 半开，若立刻又漏，重新冻结
            s.state = State.HALF_OPEN
            return self._trip(s, now, reason)

        if s.state == State.HALF_OPEN:
            return self._trip(s, now, reason)   # 半开探测失败

        s.blocks += 1
        s.events.append(now)
        s.events = [t for t in s.events if now - t <= self.window]
        if len(s.events) >= self.threshold:
            return self._trip(s, now, reason)

        s.state = State.WATCH
        self.save()
        return Transition(s, changed=True)

    def on_clean(self, key: str, now: float | None = None) -> Transition:
        with self._lock:
            return self._on_clean(key, now)

    def _on_clean(self, key: str, now: float | None = None) -> Transition:
        now = self.clock() if now is None else now
        s = self.subjects.get(key)
        if s is None:
            return Transition(Subject(key=key, name=key))
        if s.state == State.TRIPPED:
            if now < s.tripped_until:
                return Transition(s)
            # 冻结到期且本轮无泄漏 → 进入半开，先放行一个窗口观察
            s.state = State.HALF_OPEN
            s.events.clear()
            self.save()
            return Transition(s, changed=True)

        if s.state == State.HALF_OPEN:
            # 半开窗口内仍然干净 → 真正恢复
            s.state = State.NORMAL
            s.events.clear()
            self.save()
            return Transition(s, changed=True, just_released=True)
        if s.state == State.WATCH and s.window_count(now, self.window) == 0:
            s.state = State.NORMAL
            self.save()
            return Transition(s, changed=True, just_released=True)
        return Transition(s)

    def release(self, key: str) -> bool:
        """用户主动解除（界面/CLI）。不建议在风险未排除时使用。"""
        with self._lock:
            return self._release(key)

    def _release(self, key: str) -> bool:
        s = self.subjects.get(key)
        if not s or s.state not in (State.TRIPPED, State.HALF_OPEN):
            return False
        s.state = State.NORMAL
        s.tripped_until = 0.0
        s.events.clear()
        s.reason = ""
        self.save()
        return True

    def tripped(self) -> list[Subject]:
        with self._lock:
            t = self.clock()
            return [s for s in list(self.subjects.values())
                    if s.state == State.TRIPPED and t < s.tripped_until]

    def remaining(self, s: Subject, now: float | None = None) -> int:
        with self._lock:
            now = self.clock() if now is None else now
            return max(0, int(s.tripped_until - now))
