"""地区基线：推断、解析与匹配。"""
from __future__ import annotations

import unittest

from pyladon_guard import regions as R


class Infer(unittest.TestCase):
    def test_by_timezone_name(self):
        self.assertEqual(R.infer(8, "China Standard Time").id, "cn")
        self.assertEqual(R.infer(9, "Tokyo Standard Time").id, "jp")
        self.assertEqual(R.infer(0, "GMT Standard Time").id, "gb")

    def test_by_offset_when_name_unknown(self):
        self.assertEqual(R.infer(9, "某某时区").id, "jp")
        self.assertEqual(R.infer(8, "").id, "cn")

    def test_falls_back_without_crash(self):
        r = R.infer(99, "")
        self.assertIsNotNone(r)


class Resolve(unittest.TestCase):
    def test_explicit_wins(self):
        r, src = R.resolve("us", 8, "China Standard Time")
        self.assertEqual(r.id, "us")
        self.assertEqual(src, "user")

    def test_auto_uses_machine(self):
        r, src = R.resolve("auto", 8, "China Standard Time")
        self.assertEqual(r.id, "cn")
        self.assertEqual(src, "auto")

    def test_unknown_id_becomes_auto(self):
        r, src = R.resolve("mars", 9, "Tokyo Standard Time")
        self.assertEqual(r.id, "jp")
        self.assertEqual(src, "auto")

    def test_empty_string(self):
        r, src = R.resolve("", 8, "")
        self.assertEqual(src, "auto")


class Match(unittest.TestCase):
    def test_multi_zone_region(self):
        us = R.get("us")
        for off in (-10, -8, -5, -4):
            self.assertTrue(R.tz_match(us, off), off)
        self.assertFalse(R.tz_match(us, 8))

    def test_half_hour_zone(self):
        au = R.get("au")
        self.assertTrue(R.tz_match(au, 9.5))

    def test_lang(self):
        jp = R.get("jp")
        self.assertTrue(R.lang_match(jp, "ja-JP"))
        self.assertFalse(R.lang_match(jp, "zh-CN"))
        hk = R.get("hk")
        self.assertTrue(R.lang_match(hk, "zh-HK"))
        self.assertTrue(R.lang_match(hk, "en-US"))

    def test_primary_offset(self):
        self.assertEqual(R.primary_offset(R.get("us")), -5)
        self.assertEqual(R.primary_offset(R.get("jp")), 9)


class Options(unittest.TestCase):
    def test_list_shape(self):
        opts = R.options()
        self.assertEqual(opts[0]["id"], R.AUTO)
        self.assertGreaterEqual(len(opts), 11)
        for o in opts[1:]:
            self.assertIn("name", o)
            self.assertIn("utc", o)

    def test_all_regions_have_rhythm(self):
        for r in R.REGIONS:
            self.assertGreater(r.work[1], r.work[0], r.id)
            self.assertGreater(r.lunch[0], 0, r.id)
            self.assertTrue(r.tip, r.id)


if __name__ == "__main__":
    unittest.main()
