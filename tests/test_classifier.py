"""判定逻辑单测。不依赖真实网络与管理员权限。

运行：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard import leaks as L  # noqa: E402
from pyladon_guard import netmode as N  # noqa: E402
from pyladon_guard.netmode import (  # noqa: E402
    MODE_OFF, MODE_PAC, MODE_PROXY, MODE_TUN, MODE_TUN_PROXY,
    NetState, ProxyState,
)


def state(mode: str, *, tun_takes=False, has_tun=False) -> NetState:
    return NetState(
        proxy=ProxyState(enabled=mode in (MODE_PROXY, MODE_PAC, MODE_TUN_PROXY),
                         server="127.0.0.1:7890", host="127.0.0.1", port=7890),
        adapters=[],
        tun_ips=["198.18.0.1"],
        has_tun_adapter=has_tun,
        tun_takes_traffic=tun_takes,
        egress_ip="198.18.0.1" if tun_takes else "203.0.113.9",
        mode=mode,
    )


class TestClassify(unittest.TestCase):
    def c(self, st, lip, rip, rp=443):
        return L.classify(lip, rip, rp, st)

    def test_off_never_blocks(self):
        st = state(MODE_OFF)
        self.assertIsNone(self.c(st, "192.168.1.9", "104.18.2.1"))
        self.assertFalse(st.enforcing)

    def test_loopback_proxy_ok(self):
        st = state(MODE_PROXY)
        self.assertIsNone(self.c(st, "192.168.1.9", "127.0.0.1", 7890))

    def test_proxy_bypass(self):
        st = state(MODE_PROXY)
        self.assertEqual(self.c(st, "192.168.1.9", "104.18.2.1"), "proxy_bypass")

    def test_lan_is_not_leak(self):
        st = state(MODE_PROXY)
        self.assertIsNone(self.c(st, "192.168.1.9", "192.168.1.1", 445))

    def test_tun_active_trusts_all(self):
        st = state(MODE_TUN, tun_takes=True, has_tun=True)
        self.assertIsNone(self.c(st, "198.18.0.1", "104.18.2.1"))

    def test_tun_idle_is_critical(self):
        st = state(MODE_TUN_PROXY, tun_takes=False, has_tun=True)
        self.assertEqual(self.c(st, "192.168.1.9", "104.18.2.1"), "tun_idle")
        self.assertTrue(st.tun_declared_but_idle)

    def test_pac_unverifiable(self):
        st = state(MODE_PAC)
        self.assertEqual(self.c(st, "192.168.1.9", "104.18.2.1"), "pac_unverifiable")

    def test_fake_ip_range_ignored(self):
        # Clash 的 fake-ip（198.18.x）不是公网，不该被判成泄漏
        st = state(MODE_PROXY)
        self.assertIsNone(self.c(st, "192.168.1.9", "198.18.0.9"))

    def test_invalid_ip_is_safe(self):
        st = state(MODE_PROXY)
        self.assertIsNone(self.c(st, "192.168.1.9", "not-an-ip"))

    def test_ipv6_public_detected(self):
        st = state(MODE_PROXY)
        self.assertEqual(self.c(st, "fe80::1", "2606:4700::1111"), "proxy_bypass")

    def test_severity_mapping(self):
        self.assertEqual(L.REASONS["tun_idle"][0], "critical")
        self.assertEqual(L.REASONS["proxy_bypass"][0], "high")


class TestProxyParsing(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(N._parse_server("127.0.0.1:7890"), ("127.0.0.1", 7890))

    def test_with_scheme(self):
        self.assertEqual(N._parse_server("http://127.0.0.1:12334"),
                         ("127.0.0.1", 12334))

    def test_keyed_list(self):
        self.assertEqual(
            N._parse_server("http=127.0.0.1:8080;https=127.0.0.1:7890"),
            ("127.0.0.1", 7890))

    def test_empty(self):
        self.assertEqual(N._parse_server(None), (None, None))


class TestRateLimiter(unittest.TestCase):
    def test_same_key_throttled(self):
        from pyladon_guard.blocker import RateLimiter
        rl = RateLimiter(window=10, max_keys=4)
        self.assertTrue(rl.allow("a"))
        self.assertFalse(rl.allow("a"))
        self.assertTrue(rl.allow("b"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
