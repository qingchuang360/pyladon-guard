"""日志层测试：写入、过滤、轮转、清空、统计。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.journal import (  # noqa: E402
    KIND_EVENT, KIND_GATEWAY, KIND_PROCESS, Journal,
)


def gw(action="allow", path="/v1/messages", status=200):
    return {"kind": KIND_GATEWAY, "action": action, "method": "POST",
            "host": "api.anthropic.com", "path": path, "status": status,
            "bytes_in": 10, "bytes_out": 20, "duration_ms": 33,
            "detector": "", "subject": "", "reason": ""}


class TestJournal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "logs" / "journal.jsonl"
        self.j = Journal(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_and_tail(self):
        self.j.write(gw("allow"))
        self.j.write(gw("block", status=403))
        items = self.j.tail()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["action"], "block")   # 新的在前
        self.assertEqual(items[1]["action"], "allow")
        self.assertTrue(items[0]["ts"] > 0)

    def test_filter_by_action(self):
        for _ in range(3):
            self.j.write(gw("allow"))
        self.j.write(gw("block", status=403))
        self.assertEqual(len(self.j.tail(action="block")), 1)
        self.assertEqual(len(self.j.tail(action="allow")), 3)

    def test_filter_by_kind_and_limit(self):
        self.j.write(gw())
        self.j.write({"kind": KIND_EVENT, "event": "mode_on", "mode": "TUN"})
        self.j.write({"kind": KIND_PROCESS, "count": 2, "items": []})
        self.assertEqual(len(self.j.tail(kind=KIND_EVENT)), 1)
        self.assertEqual(len(self.j.tail(limit=2)), 2)

    def test_since_filter(self):
        self.j.write(gw())
        first = self.j.tail(limit=1)[0]["ts"]
        self.j.write(gw())
        got = self.j.tail(since_ms=first + 1)
        self.assertEqual(len(got), 1)

    def test_persists_to_disk(self):
        self.j.write(gw())
        self.assertTrue(self.path.exists())
        lines = self.path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("api.anthropic.com", lines[0])

    def test_disabled_writes_nothing(self):
        j = Journal(self.path, enabled=False)
        j.write(gw())
        self.assertFalse(self.path.exists())
        self.assertEqual(len(j.tail()), 1)      # 内存里仍有，UI 可看

    def test_rotation(self):
        j = Journal(self.path, max_bytes=200, keep=2)
        for _ in range(50):
            j.write(gw())
        rotated = self.path.with_name(self.path.name + ".1")
        self.assertTrue(rotated.exists(), "超过 max_bytes 应轮转")
        self.assertLess(self.path.stat().st_size, 200 * 3)

    def test_stats_and_clear(self):
        self.j.write(gw("allow"))
        self.j.write(gw("block", status=403))
        self.j.write({"kind": KIND_EVENT, "event": "x"})
        st = self.j.stats()
        self.assertEqual(st["counts"]["allow"], 1)
        self.assertEqual(st["counts"]["block"], 1)
        self.assertEqual(st["counts"]["event"], 1)

        self.j.clear()
        self.assertEqual(self.j.tail(), [])
        self.assertEqual(self.j.stats()["counts"]["allow"], 0)

    def test_no_path_does_not_raise(self):
        j = Journal(None)
        j.write(gw())
        self.assertEqual(len(j.tail()), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestSeries(unittest.TestCase):
    """趋势图的数据源：分桶、合计、进程榜。"""

    def setUp(self):
        from pathlib import Path
        import tempfile
        from pyladon_guard.journal import Journal
        self.tmp = tempfile.TemporaryDirectory()
        self.j = Journal(Path(self.tmp.name) / "journal.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_series_buckets(self):
        for v in ("allow", "allow", "warn", "block"):
            self.j.write({"kind": "conn", "verdict": v, "proc": "python.exe"})
        d = self.j.series(minutes=10, buckets=10)
        self.assertEqual(d["total"], {"allow": 2, "warn": 1, "block": 1})
        self.assertEqual(sum(b["allow"] + b["warn"] + b["block"]
                             for b in d["series"]), 4)
        self.assertEqual(d["top"][0]["proc"], "python.exe")
        self.assertEqual(d["top"][0]["count"], 4)

    def test_series_ignores_non_conn(self):
        self.j.write({"kind": "event", "event": "mode_on"})
        self.j.write({"kind": "process", "pid": 1})
        d = self.j.series(minutes=10, buckets=10)
        self.assertEqual(d["total"], {"allow": 0, "warn": 0, "block": 0})

    def test_series_window_excludes_old(self):
        import time
        from unittest import mock
        self.j.write({"kind": "conn", "verdict": "allow", "proc": "old.exe"})
        later = time.time() + 3600
        with mock.patch("pyladon_guard.journal.time.time", return_value=later):
            d = self.j.series(minutes=5, buckets=5)
        self.assertEqual(d["total"]["allow"], 0)
