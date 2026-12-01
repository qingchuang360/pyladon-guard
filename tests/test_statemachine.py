"""状态机单测：重点验证「窗口内 N 次 → 冻结至当晚 23:59:59」。

运行：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.statemachine import (  # noqa: E402
    Machine, State, end_of_day,
)


class Clock:
    def __init__(self, t: float = 1_700_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, d: float) -> None:
        self.t += d


class TestEscalation(unittest.TestCase):
    def setUp(self):
        self.clk = Clock()
        self.m = Machine(window=15.0, threshold=5, clock=self.clk)

    def test_below_threshold_is_watch(self):
        for _ in range(4):
            self.m.on_leak("pid:1", "claude.exe", "代理泄露")
        s = self.m.get("pid:1")
        self.assertEqual(s.state, State.WATCH)
        self.assertEqual(s.blocks, 4)

    def test_fifth_leak_trips_to_end_of_day(self):
        tr = None
        for _ in range(5):
            tr = self.m.on_leak("pid:1", "claude.exe", "代理泄露")
        self.assertTrue(tr.just_tripped)
        s = self.m.get("pid:1")
        self.assertEqual(s.state, State.TRIPPED)
        self.assertEqual(s.tripped_until, end_of_day(self.clk.t))
        lt = __import__("time").localtime(s.tripped_until)
        self.assertEqual((lt.tm_hour, lt.tm_min, lt.tm_sec), (23, 59, 59))

    def test_leaks_outside_window_do_not_accumulate(self):
        for _ in range(4):
            self.m.on_leak("pid:1", "c", "r")
            self.clk.advance(20)      # 每次跨过 15 秒窗口
        s = self.m.get("pid:1")
        self.assertNotEqual(s.state, State.TRIPPED)

    def test_tripped_stays_tripped_within_window(self):
        for _ in range(5):
            self.m.on_leak("pid:1", "c", "r")
        self.clk.advance(60)
        tr = self.m.on_leak("pid:1", "c", "r")
        self.assertFalse(tr.just_tripped)
        self.assertEqual(tr.subject.state, State.TRIPPED)

    def test_after_expiry_releak_trips_again(self):
        for _ in range(5):
            self.m.on_leak("pid:1", "c", "r")
        self.clk.advance(24 * 3600)          # 跨天
        tr = self.m.on_leak("pid:1", "c", "r")
        self.assertTrue(tr.just_tripped)
        self.assertEqual(tr.subject.state, State.TRIPPED)

    def test_clean_after_expiry_goes_half_open_then_normal(self):
        for _ in range(5):
            self.m.on_leak("pid:1", "c", "r")
        self.clk.advance(24 * 3600)          # 冻结到期
        tr1 = self.m.on_clean("pid:1")
        self.assertEqual(tr1.subject.state, State.HALF_OPEN)
        self.assertFalse(tr1.just_released)   # 先观察一个窗口，不立刻宣布恢复

        tr2 = self.m.on_clean("pid:1")
        self.assertTrue(tr2.just_released)
        self.assertEqual(tr2.subject.state, State.NORMAL)

    def test_release_clears_trip(self):
        for _ in range(5):
            self.m.on_leak("pid:1", "c", "r")
        self.assertTrue(self.m.release("pid:1"))
        s = self.m.get("pid:1")
        self.assertEqual(s.state, State.NORMAL)
        self.assertEqual(s.tripped_until, 0.0)
        self.assertFalse(self.m.release("pid:none"))


class TestPersistence(unittest.TestCase):
    def test_trip_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "state_proxy.json"
            clk = Clock()
            m = Machine(path=p, window=15, threshold=5, clock=clk)
            for _ in range(5):
                m.on_leak("pid:9", "claude.exe", "代理泄露")

            m2 = Machine(path=p, window=15, threshold=5, clock=clk)
            s = m2.get("pid:9")
            self.assertEqual(s.state, State.TRIPPED)
            self.assertEqual(s.tripped_until, end_of_day(clk.t))
            self.assertEqual(len(m2.tripped()), 1)


class TestDifferentWindows(unittest.TestCase):
    def test_dns_uses_wider_window(self):
        clk = Clock()
        m = Machine(window=60.0, threshold=3, clock=clk)
        for _ in range(3):
            m.on_leak("system:dns", "系统 DNS", "DNS 泄露")
            clk.advance(20)           # 20 秒一次，仍在 60 秒窗口内
        self.assertEqual(m.get("system:dns").state, State.TRIPPED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
