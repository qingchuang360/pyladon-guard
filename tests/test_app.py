"""验证界面托管与令牌校验。"""
from __future__ import annotations

import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.panel import Panel  # noqa: E402
from pyladon_guard.guard import Config, Guard  # noqa: E402


class TestAppRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.guard = Guard(Config(state_dir=self.tmp.name, notify=False))
        self.gw = Panel(self.guard, port=0, control_token="T0K")
        self.port = self.gw.start()

    def tearDown(self):
        self.gw.stop()
        self.tmp.cleanup()

    def _get(self, path):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
                return r.status, r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "ignore")

    def test_requires_token(self):
        code, body = self._get("/_pyladon/app")
        self.assertEqual(code, 401)
        self.assertIn("401", body)

    def test_wrong_token_rejected(self):
        code, _ = self._get("/_pyladon/app?t=WRONG")
        self.assertEqual(code, 401)

    def test_serves_html_with_token(self):
        code, body = self._get("/_pyladon/app?t=T0K")
        self.assertEqual(code, 200)
        self.assertIn("<!DOCTYPE html>", body)
        self.assertIn("Pyladon", body)
        # 页面本身不能把令牌写死进去
        self.assertNotIn("T0K", body)

    def test_app_html_exists(self):
        self.assertIsNotNone(self.gw.app_html())


if __name__ == "__main__":
    unittest.main(verbosity=2)
