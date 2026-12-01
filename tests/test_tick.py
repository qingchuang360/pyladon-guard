"""整轮 tick 的回归：确保检测器真的跑起来了。

这条是补的——之前 detectors.run() 的签名改过，调用方少传一个必填参数，
三个检测器全部抛 TypeError 被 except 吞掉，界面只显示"无泄漏"，
看起来一切正常。单测都没覆盖 tick，所以没人发现。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard.guard import Config, Guard  # noqa: E402


class TestSelftestFields(unittest.TestCase):
    """体检里展示的字段必须真实存在。

    这条是补的：删掉 kill_bypass 之后，--selftest 仍在遍历旧字段名，
    启动就抛 AttributeError，而没有任何测试覆盖它。
    """

    def test_shown_fields_exist(self):
        from pyladon_guard.__main__ import SHOWN_SETTINGS
        from pyladon_guard.settings import Settings

        s = Settings()
        for k in SHOWN_SETTINGS:
            self.assertTrue(hasattr(s, k), f"Settings 没有字段 {k}")


class TestTickRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.g = Guard(Config(state_dir=self.tmp.name, notify=False,
                              dry_run=True))

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_detector_errors(self):
        t = self.g.tick()
        errs = [n for n in t.notes if "error" in n.lower()]
        self.assertEqual(errs, [], f"检测器抛异常：{errs}")

    def test_conn_scan_happened(self):
        """网卡级扫描必须真的跑。

        这里用替身状态把 mode 设成 TUN：真实探针在本机没开代理时会返回
        MODE_OFF，扫描按设计跳过——那样测的就不是"扫描能不能跑"，
        而是"这台机器此刻有没有开代理"，属于环境依赖，不是回归。
        """
        from unittest import mock
        from pyladon_guard.netmode import MODE_TUN, NetState, ProxyState

        fake = NetState(proxy=ProxyState(), adapters=[], tun_ips=["198.18.0.1"],
                        has_tun_adapter=True, tun_takes_traffic=True,
                        egress_ip="198.18.0.1", mode=MODE_TUN)
        with mock.patch("pyladon_guard.guard.netmode.probe", return_value=fake):
            t = self.g.tick()

        errs = [n for n in t.notes if "conn:error" in n]
        self.assertEqual(errs, [], f"扫描抛异常：{errs}")
        self.assertTrue(t.conn, "扫描没有产出统计")

    def test_every_detector_reports(self):
        """三个检测器都要有机会产出找发现（哪怕是空列表）。"""
        for det in self.g.detectors:
            found = det.run(self.g.last_net) if self.g.last_net else []
            self.assertIsInstance(found, list, f"{det.name} 返回值异常")


if __name__ == "__main__":
    unittest.main(verbosity=2)
