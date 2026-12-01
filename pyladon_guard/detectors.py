"""三类泄露检测器：代理 / DNS / IP。

每个检测器只负责"发现问题"，不负责阻断与状态迁移——
那是 guard 的事。这样三类泄露能共用同一套状态机。
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from . import leaks as L
from .netmode import MODE_PROXY, MODE_TUN, MODE_TUN_PROXY, NetState
from .sysprobe import DnsCache, IpCache

# 不参与 DNS 泄漏判定的接口（系统自带，不代表真实解析路径）
_DNS_IGNORE = ("loopback", "vethernet", "hyper-v", "teredo", "isatap")


@dataclass
class Finding:
    kind: str               # proxy_leak | dns_leak | ip_leak
    severity: str           # warn | high | critical
    title: str
    detail: str
    subject_key: str
    subject_name: str
    pid: int | None = None
    proc: str = ""
    evidence: dict = field(default_factory=dict)
    # True 表示"只告警、不升级冻结"。绕过网关的连接网关看不见，
    # 拦不住它，只能报出来让用户自己判断。
    alert_only: bool = False

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "severity": self.severity,
            "title": self.title, "detail": self.detail,
            "subject": self.subject_key, "pid": self.pid,
            "proc": self.proc, "evidence": self.evidence,
            "alert_only": self.alert_only,
        }


class ProxyLeakDetector:
    name = "proxy"
    interval = 3.0
    window = 15.0
    threshold = 5           # 15 秒内被断 5 次 → 冻结
    label = "代理泄露"

    def run(self, state: NetState, watched: dict[int, str] | None = None,
            ) -> list[Finding]:
        out = []
        for lk in L.scan(state, watched):
            out.append(Finding(
                kind="proxy_leak",
                severity=lk.severity,
                title=lk.label,
                detail=f"{lk.proc or lk.pid} → {lk.remote}",
                subject_key=f"pid:{lk.pid}",
                subject_name=lk.proc or f"PID {lk.pid}",
                pid=lk.pid,
                proc=lk.proc,
                evidence={"local": lk.local, "remote": lk.remote,
                          "reason": lk.reason},
                alert_only=True,
            ))
        return out


class DnsLeakDetector:
    name = "dns"
    interval = 15.0
    window = 60.0
    threshold = 3
    label = "DNS 泄露"

    def __init__(self):
        self.cache = DnsCache(ttl=20.0)

    def run(self, state: NetState, watched: dict[int, str] | None = None,
            ) -> list[Finding]:
        # 只在 TUN 模式下判 DNS：系统代理走 CONNECT 时本地解析属正常行为
        if state.mode not in (MODE_TUN, MODE_TUN_PROXY):
            return []

        dns = self.cache.get()
        if not dns:
            return []

        tun_aliases = {a.name for a in state.adapters if a.is_tun and a.is_up}
        tun_dns: dict[str, list[str]] = {}
        phys_dns: dict[str, list[str]] = {}
        for alias, servers in dns.items():
            low = alias.lower()
            if any(k in low for k in _DNS_IGNORE):
                continue
            if alias in tun_aliases:
                tun_dns[alias] = servers
            else:
                phys_dns[alias] = servers

        if not phys_dns:
            return []

        # 物理网卡上还留着 DNS，而 TUN 上没有 → 查询几乎必然走物理链路
        severity = "critical" if not tun_dns else "warn"
        flat = [f"{alias}:{','.join(s)}" for alias, s in phys_dns.items()]
        return [Finding(
            kind="dns_leak",
            severity=severity,
            title="DNS 可能未经 TUN 解析",
            detail=("TUN 生效，但 DNS 仍配置在物理网卡上：" + "；".join(flat[:3]))
                   + ("（TUN 上也有 DNS，存在回退风险）" if tun_dns else ""),
            subject_key="system:dns",
            subject_name="系统 DNS",
            evidence={"tun_dns": tun_dns, "physical_dns": phys_dns,
                      "tun_egress": state.egress_ip},
        )]


class IpLeakDetector:
    name = "ip"
    interval = 60.0
    window = 300.0
    threshold = 3
    label = "IP 泄露"

    def __init__(self):
        self.cache = IpCache(ttl=60.0)
        self.last_ip: str | None = None
        self.last_mode: str | None = None
        self.current: str | None = None

    def run(self, state: NetState, watched: dict[int, str] | None = None,
            ) -> list[Finding]:
        if not state.enforcing:
            return []

        ip, via = self.cache.get()
        self.current = ip

        findings: list[Finding] = []

        if ip is None:
            findings.append(Finding(
                kind="ip_leak", severity="warn",
                title="公网出口探测失败",
                detail="无法获取公网回显 IP，可能是代理未放行探测域名或网络中断。",
                subject_key="system:ip", subject_name="公网出口",
                evidence={"via": via},
            ))
            return findings

        # 模式未变而出口 IP 变了 —— 风控最敏感的信号之一
        if (self.last_ip and ip != self.last_ip
                and self.last_mode == state.mode):
            findings.append(Finding(
                kind="ip_leak", severity="high",
                title="公网出口 IP 发生变化",
                detail=f"{self.last_ip} → {ip}（模式未变，仍为 {state.mode}）。"
                       "IP 漂移会打破「登录/支付/使用三处一致」的前提。",
                subject_key="system:ip", subject_name="公网出口",
                evidence={"from": self.last_ip, "to": ip, "mode": state.mode},
            ))

        self.last_ip, self.last_mode = ip, state.mode
        return findings
