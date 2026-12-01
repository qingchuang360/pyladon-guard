"""设置层测试：默认值、原子写、边界钳制、非法值拒绝。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.settings import Settings  # noqa: E402


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_creates_defaults(self):
        s = Settings.load(self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(s.interval, 3.0)
        self.assertTrue(s.alert_bypass)      # 绕过提醒默认开
        self.assertTrue(s.enforce_conn)
        self.assertEqual(s.scan_interval, 1.0)
        self.assertEqual(s.state_dir, str(self.path.parent / "guard"))

    def test_save_roundtrip(self):
        s = Settings.load(self.path)
        s.interval = 7.5
        s.scan_interval = 2.5
        s.alert_bypass = False
        s.save(self.path)

        s2 = Settings.load(self.path)
        self.assertEqual(s2.interval, 7.5)
        self.assertEqual(s2.scan_interval, 2.5)
        self.assertFalse(s2.alert_bypass)

    def test_clamp_out_of_range(self):
        s = Settings.load(self.path)
        s.apply_patch({"interval": 0, "scan_interval": 999, "port": 99999})
        self.assertEqual(s.interval, 1.0)          # 下限
        self.assertEqual(s.scan_interval, 10.0)    # 上限
        self.assertEqual(s.port, 65535)

    def test_unknown_field_rejected(self):
        s = Settings.load(self.path)
        errs: list[str] = []
        rejected = s.apply_patch({"nonsense": 1}, errors=errs)
        self.assertEqual(rejected, ["nonsense"])
        self.assertTrue(any("未知字段" in e for e in errs))

    def test_scope_fields_are_gone(self):
        """检测范围固定为全部进程，不再有 needles / all_procs。"""
        s = Settings.load(self.path)
        for gone in ("needles", "all_procs"):
            self.assertEqual(s.apply_patch({gone: "x"}), [gone])

    def test_removed_fields_are_rejected(self):
        """upstream / recheck_interval / kill_bypass 已随网关一起移除。"""
        s = Settings.load(self.path)
        for gone in ("upstream", "recheck_interval", "kill_bypass"):
            self.assertEqual(s.apply_patch({gone: "x"}), [gone])

    def test_public_view_has_no_secret(self):
        s = Settings.load(self.path)
        pub = s.public()
        self.assertIn("settings_path", pub)
        self.assertIn("bounds", pub)
        self.assertIn("restart_fields", pub)
        self.assertNotIn("control_token", pub)

    def test_temp_state_dir_is_sanitized(self):
        """临时目录写进配置必须被纠回默认位置——否则重启就崩。"""
        import json
        import tempfile
        bad = tempfile.mkdtemp()
        self.path.write_text(json.dumps({"state_dir": bad + "/guard"}),
                             encoding="utf-8")
        s = Settings.load(self.path)
        self.assertEqual(s.state_dir, str(self.path.parent / "guard"))
        self.assertNotIn(bad, s.state_dir)     # 不能停在那个临时目录上

    def test_custom_state_dir_kept(self):
        import json
        self.path.write_text(json.dumps({"state_dir": "D:/pyladon/data"}),
                             encoding="utf-8")
        s = Settings.load(self.path)
        from pathlib import Path
        self.assertEqual(Path(s.state_dir), Path("D:/pyladon/data"))

    def test_corrupt_file_falls_back(self):
        self.path.write_text("{ this is not json", encoding="utf-8")
        s = Settings.load(self.path)          # 不抛异常
        self.assertEqual(s.interval, 3.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
