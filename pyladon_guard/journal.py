"""日志：拦截 / 放行 / 事件 / 进程快照，统一写一份 JSONL。

设计取舍：
  · 磁盘是持久层，内存 ring buffer 是查询层 —— 读最近 N 条不必扫 20MB 文件
  · 按大小轮转，固定保留 3 份，不做按天切分（客户端不需要日志分析）
  · 每条记录自带 ts / kind，UI 不需要额外解析
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path

DEFAULT_MAX_MB = 20
DEFAULT_KEEP = 3
RING_SIZE = 4000

# kind 取值
KIND_GATEWAY = "gateway"      # 历史遗留：旧转发网关的请求记录，已不再产生
KIND_EVENT = "event"          # 检测器与状态机事件
KIND_PROCESS = "process"      # 被监控进程的快照
KIND_CONN = "conn"            # 网卡级连接（放行/警告/拦截三态）


class Journal:
    def __init__(self, path: Path | None, *, enabled: bool = True,
                 max_bytes: int = DEFAULT_MAX_MB * 1024 * 1024,
                 keep: int = DEFAULT_KEEP):
        self.path = Path(path) if path else None
        self.enabled = enabled
        self.max_bytes = max(1, max_bytes)
        self.keep = max(1, keep)
        self._ring: deque[dict] = deque(maxlen=RING_SIZE)
        self._lock = threading.Lock()
        self._counts = {"allow": 0, "block": 0, "event": 0, "process": 0,
                        "conn_allow": 0, "conn_warn": 0, "conn_block": 0}

    # ---------- 写 ----------
    def write(self, rec: dict) -> None:
        rec = {"ts": int(time.time() * 1000), **rec}
        with self._lock:
            self._ring.append(rec)
            self._bump(rec)
            if not self.enabled or self.path is None:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_if_needed()
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except OSError:
                pass          # 日志写不进去，也不能拖垮主流程

    def _bump(self, rec: dict) -> None:
        k = rec.get("kind")
        if k == KIND_GATEWAY:
            self._counts["allow" if rec.get("action") == "allow" else "block"] += 1
        elif k == KIND_EVENT:
            self._counts["event"] += 1
        elif k == KIND_PROCESS:
            self._counts["process"] += 1
        elif k == KIND_CONN:
            v = rec.get("verdict")
            if v in ("allow", "warn", "block"):
                self._counts["conn_" + v] += 1

    def _rotate_if_needed(self) -> None:
        if not self.path or not self.path.exists():
            return
        if self.path.stat().st_size < self.max_bytes:
            return
        for i in range(self.keep - 1, 0, -1):
            src = self.path.with_name(f"{self.path.name}.{i}")
            dst = self.path.with_name(f"{self.path.name}.{i + 1}")
            if src.exists():
                if dst.exists():
                    dst.unlink()
                src.rename(dst)
        target = self.path.with_name(f"{self.path.name}.1")
        if target.exists():
            target.unlink()
        self.path.rename(target)

    # ---------- 读 ----------
    def tail(self, *, kind: str | None = None, action: str | None = None,
             verdict: str | None = None, limit: int = 100,
             since_ms: int | None = None,
             disk_fallback: bool = False) -> list[dict]:
        """最近 N 条（新的在前），按 kind / action / 时间过滤。

        disk_fallback=True 时，内存不足就回落读文件——CLI 在新进程里查历史
        日志必须用它（ring 是进程内的，重启就空了）。
        """
        n = max(1, min(int(limit), RING_SIZE))
        out: list[dict] = []
        with self._lock:
            if disk_fallback and len(self._ring) < n:
                return self._tail_disk(n, kind, action, verdict, since_ms)
            for rec in reversed(self._ring):
                if kind and rec.get("kind") != kind:
                    continue
                if action and rec.get("action") != action:
                    continue
                if verdict and rec.get("verdict") != verdict:
                    continue
                if since_ms and rec.get("ts", 0) < since_ms:
                    continue
                out.append(rec)
                if len(out) >= n:
                    break
        return out

    def _tail_disk(self, n: int, kind, action, verdict, since_ms) -> list[dict]:
        if not self.path or not self.path.exists():
            return []
        keep: deque[dict] = deque(maxlen=n)
        try:
            with self.path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if kind and rec.get("kind") != kind:
                        continue
                    if action and rec.get("action") != action:
                        continue
                    if verdict and rec.get("verdict") != verdict:
                        continue
                    if since_ms and rec.get("ts", 0) < since_ms:
                        continue
                    keep.append(rec)
        except OSError:
            return []
        return list(reversed(keep))

    def counts_from_disk(self) -> dict:
        """跨进程序列化统计：CLI 新起进程时内存计数是 0，得读文件。"""
        c = {"allow": 0, "block": 0, "event": 0, "process": 0,
             "conn_allow": 0, "conn_warn": 0, "conn_block": 0}
        if not self.path or not self.path.exists():
            return c
        try:
            with self.path.open("r", encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    k = rec.get("kind")
                    if k == KIND_GATEWAY:
                        c["allow" if rec.get("action") == "allow" else "block"] += 1
                    elif k == KIND_EVENT:
                        c["event"] += 1
                    elif k == KIND_PROCESS:
                        c["process"] += 1
                    elif k == KIND_CONN:
                        v = rec.get("verdict")
                        if v in ("allow", "warn", "block"):
                            c["conn_" + v] += 1
        except OSError:
            pass
        return c

    # ---------- 趋势 ----------
    def _tail_lines(self, max_bytes: int = 2 * 1024 * 1024):
        """只读文件尾部。日志是追加写的，最后 2MB 足够画一小时的趋势。"""
        if not self.path or not self.path.exists():
            return list(self._ring)
        size = self.path.stat().st_size
        start = max(0, size - max_bytes)
        records = []
        try:
            with self.path.open("rb") as f:
                if start:
                    f.seek(start)
                    f.readline()          # 丢掉被截断的首行
                for raw in f:
                    try:
                        records.append(json.loads(raw.decode("utf-8")))
                    except (ValueError, UnicodeDecodeError):
                        continue
        except OSError:
            return list(self._ring)
        return records or list(self._ring)

    def series(self, minutes: int = 60, buckets: int = 30) -> dict:
        """按时间分桶的连接趋势 + 进程 TOP。

        只统计 kind=conn 的记录；每条是"新连接或结论变化"，
        所以这里画的是**新增连接数**，不是并发数。
        """
        minutes = max(1, min(minutes, 24 * 60))
        buckets = max(4, min(buckets, 120))
        now = int(time.time() * 1000)
        window_ms = minutes * 60 * 1000
        start = now - window_ms
        step = window_ms // buckets

        rows = [{"t": start + i * step, "allow": 0, "warn": 0, "block": 0}
                for i in range(buckets)]
        procs: dict[str, int] = {}
        total = {"allow": 0, "warn": 0, "block": 0}

        for rec in self._tail_lines():
            if rec.get("kind") != KIND_CONN:
                continue
            ts = int(rec.get("ts") or 0)
            if ts < start:
                continue
            v = rec.get("verdict")
            if v not in total:
                continue
            idx = min(buckets - 1, max(0, (ts - start) // step))
            rows[idx][v] += 1
            total[v] += 1
            name = str(rec.get("proc") or "?")
            procs[name] = procs.get(name, 0) + 1

        top = [{"proc": k, "count": n}
               for k, n in sorted(procs.items(), key=lambda kv: -kv[1])[:6]]
        return {"window": minutes, "buckets": buckets, "step": step,
                "series": rows, "total": total, "top": top,
                "at": now}

    def stats(self) -> dict:
        with self._lock:
            counts = dict(self._counts)
            size = self.path.stat().st_size if self.path and self.path.exists() else 0
        return {
            "counts": counts,
            "ring": len(self._ring),
            "file_size": size,
            "max_bytes": self.max_bytes,
            "keep": self.keep,
            "path": str(self.path) if self.path else "",
            "enabled": self.enabled,
        }

    def clear(self) -> None:
        with self._lock:
            self._ring.clear()
            for k in self._counts:
                self._counts[k] = 0
            if self.path:
                for p in [self.path] + [
                        self.path.with_name(f"{self.path.name}.{i}")
                        for i in range(1, self.keep + 1)]:
                    try:
                        if p.exists():
                            p.unlink()
                    except OSError:
                        pass
