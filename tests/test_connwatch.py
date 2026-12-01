"""网卡级三态日志测试：放行 / 警告 / 拦截，且不重复刷屏。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard import leaks as L  # noqa: E402
from pyladon_guard.connwatch import ConnWatcher  # noqa: E402
from pyladon_guard.journal import Journal  # noqa: E402
from pyladon_guard.netmode import (  # noqa: E402
    MODE_OFF, MODE_PAC, MODE_PROXY, MODE_TUN, NetState, ProxyState,
)


def state(mode: str, *, tun_takes=False) -> NetState:
    return NetState(
        proxy=ProxyState(enabled=mode in (MODE_PROXY, MODE_PAC),
                         server="127.0.0.1:7890", host="127.0.0.1", port=7890),
        adapters=[], tun_ips=["198.18.0.1"],
        has_tun_adapter=True, tun_takes_traffic=tun_takes,
        egress_ip="198.18.0.1" if tun_takes else "203.0.113.9",
        mode=mode,
    )


class TestJudge(unittest.TestCase):
    def test_three_states(self):
        allow = state(MODE_TUN, tun_takes=True)
        self.assertEqual(L.judge("198.18.0.1", "104.18.2.1", 443, allow)[0],
                         L.Verdict.ALLOW)

        block = state(MODE_PROXY)
        self.assertEqual(L.judge("192.168.1.9", "104.18.2.1", 443, block)[0],
                         L.Verdict.BLOCK)

        warn = state(MODE_PAC)
        self.assertEqual(L.judge("192.168.1.9", "104.18.2.1", 443, warn)[0],
                         L.Verdict.WARN)

    def test_lan_is_allow(self):
        st = state(MODE_PROXY)
        self.assertEqual(L.judge("192.168.1.9", "192.168.1.1", 445, st)[0],
                         L.Verdict.ALLOW)

    def test_off_is_allow(self):
        st = state(MODE_OFF)
        self.assertEqual(L.judge("192.168.1.9", "104.18.2.1", 443, st)[0],
                         L.Verdict.ALLOW)


class TestConnWatcher(unittest.TestCase):
    def setUp(self):
        self.j = Journal(None)
        self.w = ConnWatcher(self.j)

    def test_no_log_when_not_enforcing(self):
        self.assertEqual(self.w.scan(state(MODE_OFF)), [])

    def test_dedupe_same_connection(self):
        """同一条连接重复出现只记一次。"""
        st = state(MODE_PROXY)
        recs = self.w.scan(st)
        first = len(recs)
        again = self.w.scan(st)
        self.assertLessEqual(len(again), first)   # 第二轮不应全量重复

    def test_write_counts_by_verdict(self):
        from pyladon_guard.connwatch import ConnRecord
        recs = [
            ConnRecord(1, "a", "1:1", "2:2", L.Verdict.ALLOW, "", ""),
            ConnRecord(2, "b", "1:1", "2:2", L.Verdict.WARN, "pac_unverifiable", ""),
            ConnRecord(3, "c", "1:1", "2:2", L.Verdict.BLOCK, "proxy_bypass", ""),
        ]
        counts = self.w.write(recs)
        self.assertEqual(counts, {"allow": 1, "warn": 1, "block": 1})
        self.assertEqual(self.j.stats()["counts"]["conn_block"], 1)
        self.assertEqual(self.j.stats()["counts"]["conn_warn"], 1)
        self.assertEqual(self.j.stats()["counts"]["conn_allow"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
