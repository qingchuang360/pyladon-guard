"""控制面测试：客户端设置页通过 HTTP 读写设置。

验证三件事：
  1. 读设置不需要口令，写设置必须带 x-pyladon-token
  2. 合法修改立即生效（热更新）并落盘
  3. 非法值整批拒绝，不落盘、不半生效
"""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.panel import Panel  # noqa: E402
from pyladon_guard.guard import Guard  # noqa: E402
from pyladon_guard.settings import Settings  # noqa: E402


class TestControlPlane(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.s = Settings.load(self.path)
        self.guard = Guard(self.s.to_config(), settings=self.s)
        self.gw = Panel(self.guard, port=0, control_token="TEST-TOKEN")
        self.port = self.gw.start()

    def tearDown(self):
        self.gw.stop()
        self.tmp.cleanup()

    def _call(self, route: str, method="GET", payload=None, token=None):
        url = f"http://127.0.0.1:{self.port}/_pyladon/{route}"
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("x-pyladon-token", token)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, json.loads(raw) if raw else {}

    # ---------- 读 ----------
    def test_get_settings_without_token(self):
        code, body = self._call("settings")
        self.assertEqual(code, 200)
        self.assertEqual(body["interval"], 3.0)
        self.assertTrue(body["alert_bypass"])
        self.assertIn("settings_path", body)

    # ---------- 写 ----------
    def test_put_without_token_rejected(self):
        code, body = self._call("settings", "PUT", {"interval": 5})
        self.assertEqual(code, 401)
        self.assertEqual(self.guard.cfg.interval, 3.0)   # 未生效

    def test_put_with_token_applies_hot(self):
        code, body = self._call("settings", "PUT",
                                {"alert_bypass": False, "interval": 9},
                                token="TEST-TOKEN")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("alert_bypass", body["changed"])
        # 热更新：运行时配置与通知器同步变化
        self.assertFalse(self.guard.cfg.alert_bypass)
        self.assertEqual(self.guard.cfg.interval, 9.0)
        self.assertTrue(self.guard.notifier.enabled)   # notify 仍为默认 True

    def test_put_persists_to_disk(self):
        self._call("settings", "PUT", {"scan_interval": 2.5},
                   token="TEST-TOKEN")
        s2 = Settings.load(self.path)
        self.assertEqual(s2.scan_interval, 2.5)

    def test_put_invalid_rejected_atomically(self):
        code, body = self._call("settings", "PUT",
                                {"interval": 6, "nonsense": 1},
                                token="TEST-TOKEN")
        self.assertEqual(code, 400)
        self.assertIn("nonsense", body["rejected"])
        # 同一批里的合法字段也不能落地
        self.assertEqual(self.guard.cfg.interval, 3.0)
        self.assertEqual(Settings.load(self.path).interval, 3.0)

    def test_out_of_range_is_clamped_not_rejected(self):
        code, body = self._call("settings", "PUT", {"interval": 999},
                                token="TEST-TOKEN")
        self.assertEqual(code, 200)
        self.assertEqual(body["settings"]["interval"], 60.0)

    def test_restart_required_reported(self):
        code, body = self._call("settings", "PUT", {"port": 18080},
                                token="TEST-TOKEN")
        self.assertEqual(code, 200)
        self.assertIn("port", body["restart_required"])

    # ---------- 状态与解除 ----------
    def test_status_route(self):
        code, body = self._call("status")
        self.assertEqual(code, 200)
        self.assertIn("panel", body)
        self.assertIn("guard", body)
        self.assertIn("net", body["guard"])
        self.assertIn("detectors", body["guard"])

    def test_release_route(self):
        for _ in range(5):
            self.guard.machines["proxy"].on_leak("pid:7", "claude.exe", "x")
        code, body = self._call("release", "POST", {"key": "pid:7"},
                                token="TEST-TOKEN")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])

    def test_logs_route(self):
        self.guard.journal.write({"kind": "conn", "verdict": "block",
                                  "proc": "python.exe", "remote": "1.1.1.1:443"})
        code, body = self._call("logs?limit=5")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(body["items"]), 1)
        self.assertIn("stats", body)
        self.assertEqual(body["items"][0]["verdict"], "block")

    def test_logs_filter_by_verdict(self):
        j = self.guard.journal
        j.write({"kind": "conn", "verdict": "allow", "remote": "a"})
        j.write({"kind": "conn", "verdict": "warn", "remote": "b"})
        j.write({"kind": "conn", "verdict": "block", "remote": "c"})
        code, body = self._call("logs?kind=conn&verdict=block")
        self.assertEqual(code, 200)
        self.assertTrue(all(i["verdict"] == "block" for i in body["items"]))

    def test_processes_route(self):
        code, body = self._call("processes")
        self.assertEqual(code, 200)
        self.assertIn("items", body)
        self.assertIsInstance(body["items"], list)

    def test_logs_clear(self):
        self.guard.journal.write({"kind": "conn", "verdict": "allow",
                                  "remote": "a"})
        code, _ = self._call("logs", "DELETE", {}, token="TEST-TOKEN")
        self.assertEqual(code, 200)
        self.assertEqual(self.guard.journal.tail(), [])

    def test_not_a_proxy(self):
        """非控制面路径必须被明确拒绝，不能被当代理使用。"""
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/v1/messages", timeout=5)
            self.fail("应当返回 404")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)
            body = json.loads(e.read())
            self.assertEqual(body["error"]["type"], "pyladon_not_a_proxy")

    def test_connect_is_rejected(self):
        """CONNECT 隧道也必须拒绝——本端口不是代理。"""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n\r\n")
        head = s.recv(200)
        s.close()
        self.assertIn(b"405", head.split(b"\r\n")[0])

    def test_unknown_route_404(self):
        code, _ = self._call("nope")
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
