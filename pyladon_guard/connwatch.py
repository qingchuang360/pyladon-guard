"""网卡级流量观察。

位置和 HTTP 网关根本不同：
  网关只看「Claude Code 发给上游的 API 请求」——地址级。
  本模块看「本机所有进程的全部 TCP 连接」——网卡级。

因为 Claude Code 不止调 API：它开浏览器、跑 python 脚本、拉 git，
这些都不经过网关。只有站在网卡这一层，才谈得上"全部流量都检查"。

三态结论：放行 / 警告 / 拦截。每条新连接只落一次日志，结论变化时补一条。
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import psutil

from . import leaks as L
from .journal import KIND_CONN, Journal
from .netmode import NetState


@dataclass
class ConnRecord:
    pid: int
    proc: str
    local: str
    remote: str
    verdict: str
    reason: str
    detail: str
    proto: str = "tcp"

    def as_dict(self) -> dict:
        return {
            "kind": KIND_CONN, "verdict": self.verdict, "proto": self.proto,
            "pid": self.pid, "proc": self.proc,
            "local": self.local, "remote": self.remote,
            "reason": self.reason, "detail": self.detail,
        }


def _proc_name(pid: int) -> str:
    if not pid:
        return "系统"          # pid 0 = 内核/系统持有的套接字
    try:
        return psutil.Process(pid).name()
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return "?"


class ConnWatcher:
    """枚举全部 TCP 连接、给每条一个三态结论、按需落日志。"""

    def __init__(self, journal: Journal, *, ttl: float = 120.0,
                 max_seen: int = 4000):
        self.journal = journal
        self.ttl = ttl
        self.max_seen = max_seen
        self._seen: dict[tuple, tuple[str, float]] = {}
        self._names: dict[int, str] = {}

    # ---------- 工具 ----------
    def _name(self, pid: int) -> str:
        n = self._names.get(pid)
        if n is None:
            n = _proc_name(pid)
            if len(self._names) > 512:
                self._names.clear()
            self._names[pid] = n
        return n

    def _prune(self, now: float) -> None:
        if len(self._seen) <= self.max_seen:
            return
        dead = [k for k, (_v, ts) in self._seen.items() if now - ts > self.ttl]
        for k in dead:
            self._seen.pop(k, None)

    # ---------- 扫描 ----------
    def scan(self, state: NetState) -> list[ConnRecord]:
        """返回本轮**新出现或结论变化**的连接记录（用于落日志）。

        范围是本机全部进程，不按名字筛选。
        """
        if not state.enforcing:
            return []

        now = time.time()
        out: list[ConnRecord] = []
        live: set[tuple] = set()

        rows = []
        for proto in ("tcp", "udp"):
            try:
                rows.extend((proto, c) for c in psutil.net_connections(kind=proto))
            except (psutil.AccessDenied, OSError):
                continue

        for proto, c in rows:
            if not c.raddr:
                continue          # 未连接的 UDP 套接字没有对端，判不了
            pid = c.pid or 0
            rip, rport = c.raddr[0], c.raddr[1]
            lip = c.laddr[0] if c.laddr else ""
            lport = c.laddr[1] if c.laddr else 0
            pname = self._name(pid)
            verdict, reason, detail = L.judge(lip, rip, rport, state, pname)

            if proto == "udp" and verdict == L.Verdict.BLOCK:
                # UDP 无连接可断，只能如实降级为告警
                verdict = L.Verdict.WARN
                detail = "UDP 无法断开，仅记录"

            key = (pid, lip, lport, rip, rport, proto)
            live.add(key)
            prev = self._seen.get(key)
            if prev is not None and prev[0] == verdict:
                self._seen[key] = (verdict, now)   # 续命，不重复记
                continue

            self._seen[key] = (verdict, now)
            out.append(ConnRecord(
                pid=pid, proc=pname,
                local=f"{lip}:{lport}", remote=f"{rip}:{rport}",
                verdict=verdict, reason=reason, detail=detail, proto=proto,
            ))

        # 已关闭的连接从 seen 里清掉，避免 psutil 端口复用时误判"结论未变"
        if len(self._seen) > len(live) * 3:
            for k in [k for k in self._seen if k not in live]:
                self._seen.pop(k, None)
        self._prune(now)
        return out

    # ---------- 落日志 ----------
    def write(self, records: list[ConnRecord]) -> dict:
        counts = {"allow": 0, "warn": 0, "block": 0}
        for r in records:
            self.journal.write(r.as_dict())
            counts[r.verdict] = counts.get(r.verdict, 0) + 1
        return counts
