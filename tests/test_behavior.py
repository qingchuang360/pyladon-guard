"""行为特征：解析、口径、峰值与作息判定。"""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pyladon_guard import behavior as B
from pyladon_guard import profiles as P


def _hourly(values):
    return [{"h": h, "total": v, "calls": 1 if v else 0, "in": v, "out": 0,
             "cw": 0, "cr": 0} for h, v in enumerate(values)]


CN = B.REGIONS["cn"]


class TimeParse(unittest.TestCase):
    def test_iso_z(self):
        d = B._parse_ts("2026-11-07T05:48:17.489Z")
        self.assertEqual(d.tzinfo, timezone.utc)
        self.assertEqual(d.hour, 5)

    def test_epoch_seconds_and_ms(self):
        d = B._parse_ts(1794000000)
        self.assertIsNotNone(d)
        self.assertEqual(int((B._parse_ts(1794000000000) - d).total_seconds()), 0)

    def test_garbage(self):
        self.assertIsNone(B._parse_ts(""))
        self.assertIsNone(B._parse_ts("not-a-date"))
        self.assertIsNone(B._parse_ts(None))


class Peak(unittest.TestCase):
    def test_ring_wraps_midnight(self):
        v = [3] * 24
        v[23], v[0], v[1] = 100, 90, 80
        v[12] = 0
        peak = B.find_peak(_hourly(v))
        self.assertEqual(peak["start"], 23)
        self.assertEqual(peak["width"], 3)
        self.assertEqual(peak["end"], 2)

    def test_empty(self):
        peak = B.find_peak(_hourly([0] * 24))
        self.assertEqual(peak["total"], 0)
        self.assertEqual(peak["share"], 0)


class Judge(unittest.TestCase):
    def test_daytime_is_consistent(self):
        v = [0] * 24
        for h in range(9, 18):
            v[h] = 100
        r = B.judge(_hourly(v), CN, sum(v))
        self.assertEqual(r["verdict"], "符合")
        self.assertGreaterEqual(r["score"], 85)
        self.assertIn("work_hours", r["flags"])

    def test_night_shift_is_flagged(self):
        v = [0] * 24
        for h in (1, 2, 3, 4, 5):
            v[h] = 200
        r = B.judge(_hourly(v), CN, sum(v))
        self.assertIn("late_night", r["flags"])
        self.assertIn("timezone_shift", r["flags"])
        self.assertLess(r["score"], 70)
        self.assertIn("时区", r["note"])

    def test_evening_only(self):
        v = [0] * 24
        for h in (20, 21, 22):
            v[h] = 150
        r = B.judge(_hourly(v), CN, sum(v))
        self.assertIn("off_hours", r["flags"])
        self.assertNotIn("work_hours", r["flags"])
        self.assertLess(r["score"], 85)

    def test_no_data(self):
        r = B.judge(_hourly([0] * 24), CN, 0)
        self.assertIsNone(r["score"])
        self.assertEqual(r["verdict"], "无数据")


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self._old_dir = P.DIR
        P.DIR = root
        B.clear_cache()

    def tearDown(self):
        P.DIR = self._old_dir
        B.clear_cache()
        self.tmp.cleanup()

    def _profile(self, pid, usage, extra=None):
        data = {"id": pid, "display": f"Pyladon For {pid.title()}", "short": pid,
                "config_dir": str(self.root / pid), "usage": usage}
        data.update(extra or {})
        (self.root / f"{pid}.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (self.root / pid).mkdir(parents=True, exist_ok=True)

    def test_claude_counts_all_four_segments(self):
        self._profile("claude", {"format": "claude",
                                 "sources": ["./projects/**/*.jsonl"]})
        d = self.root / "claude" / "projects" / "p"
        d.mkdir(parents=True)
        now = datetime.now(timezone.utc).astimezone()
        rows = []
        for i in range(12):
            ts = (now - timedelta(minutes=40 - i * 3)).isoformat()
            rows.append({"type": "assistant", "sessionId": "s1", "timestamp": ts,
                         "message": {"model": "m", "usage": {
                             "input_tokens": 10, "output_tokens": 5,
                             "cache_creation_input_tokens": 2,
                             "cache_read_input_tokens": 100}}})
        # 无 usage 的行要跳过
        rows.append({"type": "user", "timestamp": rows[-1]["timestamp"],
                     "message": {"role": "user"}})
        (d / "a.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
            encoding="utf-8")

        out = B.report("claude", 30, use_cache=False)
        self.assertTrue(out["available"])
        self.assertEqual(out["totals"]["calls"], 12)
        self.assertEqual(out["totals"]["sessions"], 1)
        self.assertEqual(out["totals"]["total"], 12 * (10 + 5 + 2 + 100))
        self.assertEqual(out["totals"]["cr"], 1200)

    def test_codex_does_not_double_count_cached(self):
        self._profile("codex", {"format": "codex",
                                "sources": ["./sessions/**/*.jsonl"]})
        d = self.root / "codex" / "sessions" / "2026" / "01" / "01"
        d.mkdir(parents=True)
        now = datetime.now(timezone.utc).astimezone()
        rows = []
        for i in range(5):
            rows.append({"timestamp": (now - timedelta(minutes=10 - i)).isoformat(),
                         "payload": {"type": "token_count", "info": {
                             "last_token_usage": {"input_tokens": 1000,
                                                  "cached_input_tokens": 800,
                                                  "output_tokens": 50,
                                                  "cache_write_input_tokens": 0}}}})
        (d / "r.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows), encoding="utf-8")

        out = B.report("codex", 30, use_cache=False)
        # input 已含 cached，总量应为 (1000+50)*5，而不是再加 800*5
        self.assertEqual(out["totals"]["total"], 1050 * 5)
        self.assertEqual(out["totals"]["cr"], 4000)

    def test_gemini_missing_is_not_an_error(self):
        self._profile("gemini", {"format": "gemini",
                                 "sources": ["./tmp/**/chats/*.json"]})
        out = B.report("gemini", 30, use_cache=False)
        self.assertFalse(out["available"])
        self.assertEqual(out["totals"]["calls"], 0)
        self.assertIn("hint", out)

    def test_gemini_recursive_tokens(self):
        self._profile("gemini", {"format": "gemini",
                                 "sources": ["./tmp/**/chats/*.json"]})
        d = self.root / "gemini" / "tmp" / "abc" / "chats"
        d.mkdir(parents=True)
        now = datetime.now(timezone.utc).astimezone()
        data = {"sessionId": "g1", "messages": [
            {"id": "1", "timestamp": now.isoformat(), "model": "g",
             "tokens": {"input": 30, "output": 10, "cached": 5, "total": 45}},
        ]}
        (d / "session-1.json").write_text(json.dumps(data), encoding="utf-8")
        out = B.report("gemini", 30, use_cache=False)
        self.assertTrue(out["available"])
        self.assertEqual(out["totals"]["total"], 45)

    def test_days_window_filters(self):
        self._profile("claude", {"format": "claude",
                                 "sources": ["./projects/**/*.jsonl"]})
        d = self.root / "claude" / "projects" / "p"
        d.mkdir(parents=True)
        old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        (d / "a.jsonl").write_text(json.dumps({
            "type": "assistant", "sessionId": "s", "timestamp": old,
            "message": {"usage": {"input_tokens": 1, "output_tokens": 1}}}),
            encoding="utf-8")
        self.assertFalse(B.report("claude", 7, use_cache=False)["available"])

    def test_unknown_profile_falls_back(self):
        out = B.report("nope", 30, use_cache=False)
        self.assertEqual(out["profile"]["id"], "claude")


if __name__ == "__main__":
    unittest.main()
