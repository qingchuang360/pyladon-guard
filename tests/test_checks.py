"""环境自检的测试：解析、分级、去重、调度。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard import checks as C  # noqa: E402
from pyladon_guard.guard import Config, Guard  # noqa: E402
from pyladon_guard.netmode import (  # noqa: E402
    MODE_OFF, MODE_TUN, NetState, ProxyState,
)


def tun_state() -> NetState:
    return NetState(proxy=ProxyState(), adapters=[], tun_ips=["198.18.0.1"],
                    has_tun_adapter=True, tun_takes_traffic=True,
                    egress_ip="198.18.0.1", mode=MODE_TUN)


class TestParseHosts(unittest.TestCase):
    def test_skips_comments_and_blank(self):
        text = """
# comment
127.0.0.1  localhost
  # indented comment
10.0.0.1   api.anthropic.com   # 尾部注释
"""
        rows = C.parse_hosts(text)
        self.assertIn(("127.0.0.1", "localhost"), rows)
        self.assertIn(("10.0.0.1", "api.anthropic.com"), rows)
        self.assertEqual(len(rows), 2)

    def test_empty(self):
        self.assertEqual(C.parse_hosts(""), [])


class TestLevels(unittest.TestCase):
    def test_rank_and_worst(self):
        rows = [{"level": "ok"}, {"level": "unknown"}, {"level": "warn"}]
        self.assertEqual(C.worst(rows), "warn")
        self.assertEqual(C.worst([{"level": "ok"}]), "ok")
        self.assertEqual(C.worst([]), "ok")

    def test_counts(self):
        rows = [{"level": "ok"}, {"level": "risk"}, {"level": "risk"}]
        c = C.counts(rows)
        self.assertEqual(c["risk"], 2)
        self.assertEqual(c["ok"], 1)
        self.assertEqual(c["warn"], 0)

    def test_broken_check_does_not_break_batch(self):
        """单项抛异常必须降级为 unknown，其它项照跑。"""
        orig = C.CHECKS
        def boom(ctx):
            raise RuntimeError("坏了")
        try:
            C.CHECKS = [
                {"id": "boom", "cat": "l2", "name": "坏检查", "w": 1, "fn": boom},
                {"id": "proxy", "cat": "l1", "name": "代理", "w": 1, "fn": C.check_proxy},
            ]
            rows = C.run_all(None)
        finally:
            C.CHECKS = orig
        self.assertEqual(rows[0]["level"], "unknown")
        self.assertIn("异常", rows[0]["detail"])
        self.assertEqual(len(rows), 2)

    def test_all_ids_unique(self):
        ids = [i["id"] for i in C.CHECKS]
        self.assertEqual(len(ids), len(set(ids)))


class TestScore(unittest.TestCase):
    def _rows(self, *levels):
        return [{"id": str(i), "cat": "l1", "name": "x", "w": 10,
                 "level": lv, "detail": "", "advice": ""}
                for i, lv in enumerate(levels)]

    def test_all_ok_is_zero(self):
        s = C.score(self._rows("ok", "ok"))
        self.assertEqual(s["score"], 0)
        self.assertEqual(s["level"], "低风险")

    def test_all_risk_is_hundred(self):
        s = C.score(self._rows("risk", "risk"))
        self.assertEqual(s["score"], 100)
        self.assertEqual(s["level"], "极高风险")

    def test_warn_is_about_half(self):
        s = C.score(self._rows("warn", "warn"))
        self.assertEqual(s["score"], 55)

    def test_unknown_excluded_from_denominator(self):
        """没测的项不能算"没问题"，也不能拉低分数。"""
        s = C.score(self._rows("risk", "unknown"))
        self.assertEqual(s["score"], 100)
        self.assertEqual(s["unknown"], 1)

    def test_mixed_level(self):
        s = C.score(self._rows("ok", "risk", "warn", "ok"))
        self.assertEqual(s["score"], 39)      # (10 + 5.5) / 30
        self.assertEqual(s["level"], "中等风险")

    def test_priority_sorted_by_weight(self):
        rows = [
            {"id": "a", "cat": "l1", "name": "A", "w": 3, "level": "warn"},
            {"id": "b", "cat": "l1", "name": "B", "w": 8, "level": "risk"},
            {"id": "c", "cat": "l1", "name": "C", "w": 9, "level": "ok"},
        ]
        order = [r["id"] for r in C.priority(rows)]
        self.assertEqual(order, ["b", "a"])   # 只列命中，按 权重×等级 降序


class TestCoverage(unittest.TestCase):
    """隔离层级覆盖：每条结论都要能归位，统计要对得上。"""

    def test_items_carry_iso_and_surface(self):
        cols = {"", "L0", "L1", "L2", "L3"}
        surfaces = set(C.SURFACES) | {""}
        for it in C.CHECKS:
            self.assertIn(it.get("iso", ""), cols, it["id"])
            self.assertIn(it.get("surface", ""), surfaces, it["id"])

    def test_coverage_totals_match(self):
        rows = C.run_all(None, timeout=2)
        cov = C.coverage(rows)
        self.assertEqual([c["id"] for c in cov], ["L0", "L1", "L2", "L3"])
        counted = sum(1 for r in rows if r.get("iso"))
        self.assertEqual(sum(c["total"] for c in cov), counted)
        todo = sum(1 for r in rows
                   if r.get("iso") and r["level"] in (C.WARN, C.RISK))
        self.assertEqual(sum(c["todo"] for c in cov), todo)

    def test_new_observables_present(self):
        ids = {i["id"] for i in C.CHECKS}
        for need in ("cfgdir", "pii", "hwid", "ipv6", "proxyenv", "gitid"):
            self.assertIn(need, ids)

    def test_merged_pairs_not_duplicated(self):
        """合并后不应再出现旧 id，否则同一问题会被扣两次分。"""
        ids = {i["id"] for i in C.CHECKS}
        for gone in ("hostname", "userpath", "mac", "tzoff"):
            self.assertNotIn(gone, ids)
        self.assertEqual(len(C.CHECKS), 21)

    def test_groups_cover_all_items(self):
        known = {g["id"] for g in C.GROUPS}
        self.assertEqual([g["id"] for g in C.GROUPS],
                         ["net", "ident", "locale", "client", "run"])
        for it in C.CHECKS:
            self.assertIn(it["group"], known, it["id"])
            self.assertIn(it["nature"], C.NATURES, it["id"])

    def test_group_summary_counts(self):
        rows = C.run_all(None, timeout=2)
        gs = C.group_summary(rows)
        self.assertEqual(sum(g["total"] for g in gs), len(rows))
        self.assertEqual(sum(g["todo"] for g in gs),
                         sum(1 for r in rows if r["level"] in (C.WARN, C.RISK)))


class TestCatalog(unittest.TestCase):
    def test_cats_cover_item_cats(self):
        known = {c["id"] for c in C.CATS}
        for it in C.CHECKS:
            self.assertIn(it["cat"], known, it["id"])

    def test_manual_items_have_known_cat(self):
        known = {c["id"] for c in C.CATS}
        for cat, _name in C.MANUAL:
            self.assertIn(cat, known)


class TestProxyCheck(unittest.TestCase):
    def test_off_is_warn(self):
        st = NetState(proxy=ProxyState(), adapters=[], tun_ips=[],
                      has_tun_adapter=False, tun_takes_traffic=False,
                      egress_ip=None, mode=MODE_OFF)
        level, detail, _ = C.check_proxy(C.Ctx(state=st))
        self.assertEqual(level, C.WARN)

    def test_tun_ok(self):
        level, _d, _a = C.check_proxy(C.Ctx(state=tun_state()))
        self.assertEqual(level, C.OK)

    def test_no_state_unknown(self):
        self.assertEqual(C.check_proxy(C.Ctx(state=None))[0], C.UNKNOWN)


class TestGuardSelfcheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.g = Guard(Config(state_dir=self.tmp.name, notify=False,
                              dry_run=True))

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_records_result(self):
        res = self.g.run_selfcheck(notify=False)
        self.assertIn("results", res)
        self.assertGreater(len(res["results"]), 5)
        self.assertEqual(self.g.last_selfcheck["at"], res["at"])

    def test_second_run_flags_nothing_new(self):
        self.g.run_selfcheck(notify=False)
        res = self.g.run_selfcheck(notify=False)
        # 同样的结果第二次跑，不应再判为"新出现"
        self.assertEqual(self.g._selfcheck_seen.get("hosts"),
                         next(r["level"] for r in res["results"]
                              if r["id"] == "hosts"))

    def test_due_at_respects_interval(self):
        self.g.run_selfcheck(notify=False)
        at = self.g.last_selfcheck["at"]
        self.assertAlmostEqual(self.g.selfcheck_due_at(),
                               at + self.g.cfg.selfcheck_interval_h * 3600,
                               delta=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
