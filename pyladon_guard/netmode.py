"""出口状态探测：系统代理 / TUN / 实际出网 IP。

判定顺序刻意如此——先看"声明的开关"，再看"实际的出口"。
两者不一致，就是这个功能要抓的东西。
"""
from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field

import psutil

from .platform import ProxyState, parse_proxy_server
from .platform import current as _platform

# 兼容旧名字（测试与调用方都在用）
_parse_server = parse_proxy_server

# TUN / 代理类虚拟网卡的名字特征
_TUN_NAME = re.compile(
    r"(?i)(\btun\b|\btap\b|wintun|wireguard|openvpn|tailscale|"
    r"mihomo|clash|sing-?box|v2ray|xray|nekoray|surge|hiddify|netch)"
)
# 明确不是 TUN 的虚拟网卡，避免误判
_NOT_TUN = re.compile(
    r"(?i)(vethernet|hyper-v|default switch|loopback|bluetooth|"
    r"wan miniport|npcap|teredo|isatap|vmware|virtualbox|docker)"
)

# Clash / Mihomo 默认的 TUN 网段；Tailscale 的 CGNAT 段
_BENCH_NETS = [
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("100.64.0.0/10"),
]

# 探测出口用的目的地，纯 IP，不依赖 DNS
_PROBE_TARGETS = ["1.1.1.1", "8.8.8.8", "223.5.5.5"]

MODE_OFF = "OFF"
MODE_PROXY = "SYSTEM_PROXY"
MODE_PAC = "PAC"
MODE_TUN = "TUN"
MODE_TUN_PROXY = "TUN+PROXY"


@dataclass
class Adapter:
    name: str
    ips: list[str]
    is_up: bool
    is_tun: bool


@dataclass
class NetState:
    proxy: ProxyState
    adapters: list[Adapter]
    tun_ips: list[str]
    has_tun_adapter: bool
    tun_takes_traffic: bool
    egress_ip: str | None
    mode: str

    @property
    def enforcing(self) -> bool:
        """是否需要强制执行（代理或 TUN 任一开启）"""
        return self.mode != MODE_OFF

    @property
    def tun_declared_but_idle(self) -> bool:
        """TUN 网卡存在但没接管流量——最典型的失效状态"""
        return self.has_tun_adapter and not self.tun_takes_traffic


def read_proxy() -> ProxyState:
    """平台无关的薄包装；具体读注册表 / scutil 在 platform 层。"""
    return _platform().read_proxy()


def list_adapters() -> list[Adapter]:
    out: list[Adapter] = []
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    for name, snics in addrs.items():
        ips = [a.address for a in snics if a.family == socket.AF_INET]
        ip6 = [a.address for a in snics if a.family == socket.AF_INET6]
        up = bool(stats[name].isup) if name in stats else False
        by_name = bool(_TUN_NAME.search(name)) and not _NOT_TUN.search(name)
        # 名字匹配不上时，用地址段兜底：198.18.0.0/15 是保留的基准测试网段，
        # Clash / Mihomo / sing-box 的 TUN 默认就在这段里
        by_net = up and any(_in_bench(ip) for ip in ips)
        is_tun = (by_name or by_net) and not _NOT_TUN.search(name)
        out.append(Adapter(name=name, ips=ips, is_up=up, is_tun=is_tun))
    return out


def egress_ip(dest: str = "1.1.1.1", port: int = 443) -> str | None:
    """UDP connect 不发包，只让内核做一次路由选源，拿到出口网卡 IP。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(0.5)
        s.connect((dest, port))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def _in_bench(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in _BENCH_NETS)


def probe() -> NetState:
    proxy = read_proxy()
    adapters = list_adapters()
    tun_ips: list[str] = []
    for a in adapters:
        if a.is_tun and a.is_up:
            tun_ips.extend(a.ips)
    has_tun = any(a.is_tun and a.is_up for a in adapters)

    egress = None
    for target in _PROBE_TARGETS:
        egress = egress_ip(target)
        if egress:
            break

    tun_takes = bool(egress) and (egress in tun_ips or _in_bench(egress))

    if tun_takes and proxy.enabled:
        mode = MODE_TUN_PROXY
    elif tun_takes:
        mode = MODE_TUN
    elif proxy.enabled and proxy.server:
        mode = MODE_PROXY
    elif proxy.enabled and proxy.pac_url:
        mode = MODE_PAC
    else:
        mode = MODE_OFF

    return NetState(
        proxy=proxy,
        adapters=adapters,
        tun_ips=tun_ips,
        has_tun_adapter=has_tun,
        tun_takes_traffic=tun_takes,
        egress_ip=egress,
        mode=mode,
    )
