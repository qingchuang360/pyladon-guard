"""平台层测试：macOS 的解析逻辑用固定样本在 Windows 上验证。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyladon_guard import blocker  # noqa: E402
from pyladon_guard import netmode  # noqa: E402
from pyladon_guard.platform import Platform, set_platform  # noqa: E402
from pyladon_guard.platform.base import parse_proxy_server  # noqa: E402
from pyladon_guard.platform.macos import (  # noqa: E402
    parse_scutil_dns, parse_scutil_proxy,
)
from pyladon_guard.platform.null import NullPlatform  # noqa: E402

SCUTIL_PROXY = """<dictionary> {
  ExceptionsList : <array> {
    0 : *.local
    1 : 169.254/16
  }
  FTPPassive : 1
  HTTPEnable : 1
  HTTPPort : 7890
  HTTPProxy : 127.0.0.1
  HTTPSEnable : 1
  HTTPSPort : 7890
  HTTPSProxy : 127.0.0.1
  ProxyAutoConfigEnable : 0
  SOCKSEnable : 0
}"""

SCUTIL_DNS = """DNS configuration

resolver #1
  search domain[0] : lan
  nameserver[0] : 192.168.1.1
  if_index : 6 (en0)
  flags    : Request A records

resolver #2
  domain   : local
  options  : mdns
  nameserver[0] : 224.0.0.251
  if_index : 4 (en1)
"""


class TestScutilParsing(unittest.TestCase):
    def test_proxy_enabled(self):
        st = parse_scutil_proxy(SCUTIL_PROXY)
        self.assertTrue(st.enabled)
        self.assertEqual(st.host, "127.0.0.1")
        self.assertEqual(st.port, 7890)      # 优先 HTTPS
        self.assertIn("*.local", st.bypass)  # 数组内容没被 kv 吃掉
        self.assertIsNone(st.pac_url)

    def test_proxy_disabled(self):
        st = parse_scutil_proxy("<dictionary> {\n  HTTPEnable : 0\n}")
        self.assertFalse(st.enabled)

    def test_pac_only(self):
        st = parse_scutil_proxy(
            "<dictionary> {\n  ProxyAutoConfigEnable : 1\n"
            "  ProxyAutoConfigURLString : http://x/p.pac\n}")
        self.assertTrue(st.enabled)
        self.assertEqual(st.pac_url, "http://x/p.pac")

    def test_dns_mapping(self):
        d = parse_scutil_dns(SCUTIL_DNS)
        self.assertEqual(d.get("en0"), ["192.168.1.1"])
        self.assertEqual(d.get("en1"), ["224.0.0.251"])

    def test_dns_empty(self):
        self.assertEqual(parse_scutil_dns(""), {})


class TestProxyServerParsing(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(parse_proxy_server("127.0.0.1:7890"), ("127.0.0.1", 7890))
        self.assertEqual(parse_proxy_server("http://127.0.0.1:12334"),
                         ("127.0.0.1", 12334))
        self.assertEqual(
            parse_proxy_server("http=a:1;https=b:2"), ("b", 2))
        self.assertEqual(parse_proxy_server(None), (None, None))


class TestInjection(unittest.TestCase):
    def tearDown(self):
        set_platform(None)

    def test_base_platform_says_no(self):
        p = Platform()
        ok, msg = p.kill_connection("1.1.1.1:1", "2.2.2.2:443")
        self.assertFalse(ok)
        self.assertFalse(p.can_kill())
        self.assertIn("不支持", msg)

    def test_null_platform_reads_env_proxy(self):
        import os
        os.environ["HTTPS_PROXY"] = "http://127.0.0.1:8888"
        try:
            st = NullPlatform().read_proxy()
            self.assertTrue(st.enabled)
            self.assertEqual(st.port, 8888)
        finally:
            os.environ.pop("HTTPS_PROXY", None)

    def test_blocker_delegates_to_platform(self):
        set_platform(NullPlatform())
        self.assertFalse(blocker.can_kill())
        ok, _ = blocker.kill_connection("127.0.0.1:1", "1.1.1.1:443")
        self.assertFalse(ok)

    def test_netmode_read_proxy_delegates(self):
        set_platform(NullPlatform())
        st = netmode.read_proxy()
        self.assertIsNotNone(st)          # 不抛异常即可
        self.assertEqual(type(st).__name__, "ProxyState")


if __name__ == "__main__":
    unittest.main(verbosity=2)
