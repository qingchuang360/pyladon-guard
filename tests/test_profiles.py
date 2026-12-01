"""产品档案：一款产品 = 一个 JSON，内核不认产品名。

这里守的是抽象边界——如果哪天有人把 "claude" 又写回 checks.py，
这些用例会先失败。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard import checks, profiles  # noqa: E402
from pyladon_guard.settings import Settings  # noqa: E402


class TestProfiles(unittest.TestCase):
    def test_three_products_ship(self):
        got = set(profiles.available())
        self.assertTrue({"claude", "codex", "gemini"} <= got, got)

    def test_each_profile_is_distinct(self):
        a, b, c = (profiles.load(p) for p in ("claude", "codex", "gemini"))
        self.assertEqual(a.display, "Pyladon For Claude")
        self.assertEqual(b.display, "Pyladon For Codex")
        self.assertEqual(c.display, "Pyladon For Gemini")
        self.assertNotEqual(a.env_keys, b.env_keys)
        self.assertNotEqual(b.official_hosts, c.official_hosts)

    def test_unknown_profile_falls_back(self):
        p = profiles.load("does-not-exist")
        self.assertEqual(p.id, profiles.DEFAULT_ID)
        self.assertEqual(p.display, "Pyladon For Claude")

    def test_profile_drives_check_labels(self):
        """换档案，检查项名字与判据都要跟着换。"""
        for pid, label in (("codex", "Codex 配置"), ("gemini", "Gemini 配置")):
            rows = checks.run_all(None, timeout=2, profile=profiles.load(pid))
            item = next(r for r in rows if r["id"] == "claude_cfg")
            self.assertEqual(item["name"], label)
        rows = checks.run_all(None, timeout=2, profile=profiles.load("claude"))
        item = next(r for r in rows if r["id"] == "claude_cfg")
        self.assertEqual(item["name"], "Claude 配置")

    def test_env_check_uses_profile_keys(self):
        """环境变量检查读的是档案里声明的键，不是写死的 ANTHROPIC_*。"""
        prof = profiles.load("codex")
        self.assertTrue(prof.env_keys)
        self.assertIn("OPENAI", prof.env_keys[0])


class TestProfileSetting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_profile_accepted(self):
        s = Settings.load(self.path)
        self.assertEqual(s.apply_patch({"profile": "codex"}), [])
        self.assertEqual(s.profile, "codex")
        self.assertEqual(s.to_config().profile, "codex")

    def test_unknown_profile_rejected(self):
        s = Settings.load(self.path)
        self.assertEqual(s.apply_patch({"profile": "not-a-product"}), ["profile"])
        self.assertEqual(s.profile, "claude")


if __name__ == "__main__":
    unittest.main(verbosity=2)
