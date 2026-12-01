"""泄漏判定：把一条 TCP 连接归类为「合规 / 绕过代理 / TUN 失效」。

核心是一个纯函数 classify()，不碰系统调用，便于单测。
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass

import psutil

from .netmode import MODE_PAC, MODE_PROXY, MODE_TUN, MODE_TUN_PROXY, NetState

class Verdict:
    """网卡级流量的三种结论。日志里必须带这个标记。"""
    ALLOW = "allow"
    WARN = "warn"
    BLOCK = "block"


# 泄漏类型 → (严重度, 中文说明)
REASONS = {
    "proxy_bypass": ("high", "绕过系统代理直连公网"),
    "tun_idle": ("critical", "TUN 未接管流量，连接为直连"),
    "pac_unverifiable": ("warn", "PAC 模式下无法静态验证出口"),
}


@dataclass
class Leak:
    pid: int
    proc: str
    local: str
    remote: str
    reason: str

    @property
    def severity(self) -> str:
        return REASONS.get(self.reason, ("warn", ""))[0]

    @property
    def label(self) -> str:
        return REASONS.get(self.reason, ("", ""))[1]

    def as_dict(self) -> dict:
        return {
            "pid": self.pid,
            "proc": self.proc,
            "local": self.local,
            "remote": self.remote,
            "reason": self.reason,
            "severity": self.severity,
            "label": self.label,
        }


def _addr(ip: str):
    try:
        return ipaddress.ip_address(ip)
    except ValueError:
        return None


def is_loopback(ip: str) -> bool:
    a = _addr(ip)
    return bool(a and a.is_loopback)


def _in_bench(ip: str) -> bool:
    """198.18.0.0/15：TUN 常用的 fake-ip 段。"""
    a = _addr(ip)
    return bool(a and any(a in net for net in _BENCH))

_BENCH = [__import__("ipaddress").ip_network("198.18.0.0/15")]


def is_public(ip: str) -> bool:
    a = _addr(ip)
    return bool(a and a.is_global)


def classify(local_ip: str, remote_ip: str, remote_port: int,
             state: NetState) -> str | None:
    """返回泄漏原因；None 表示这条连接合规。"""
    # 1) 回环：要么是本地服务，要么是走本地代理（127.0.0.1:7890），都合规
    if is_loopback(remote_ip):
        return None
    # 2) 非公网（内网 / 链路本地 / CGNAT / TUN 的 fake-ip 段）：不算泄漏
    if not is_public(remote_ip):
        return None

    # 3) 公网连接
    if state.mode in (MODE_TUN, MODE_TUN_PROXY):
        # TUN 已全局接管时，任何公网连接都会被路由进 TUN，逐条无需再判
        if state.tun_takes_traffic:
            return None
        # TUN 网卡在，但出口不是 TUN → 这条连接是直连
        return "tun_idle"

    if state.mode == MODE_PROXY:
        return "proxy_bypass"

    if state.mode == MODE_PAC:
        return "pac_unverifiable"

    return None


def _proc_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return "?"


# 运行时宿主的名字。Claude Code 跑在 node / bun 里，必须再看命令行
_RUNTIMES = ("node", "bun", "deno")
# 命令行里出现这些串，才算"这就是 Claude Code"
_CMD_MARKERS = ("claude-code", "@anthropic-ai/claude", "\\claude\\",
                "/claude/", "claude.js", ".claude/")


def _matches(proc: psutil.Process, needles: tuple[str, ...]) -> bool:
    """只认两种：进程名本身就是 claude*，或 runtime 且命令行带 claude 标记。
    宽松匹配会把 WorkBuddy 之类的宿主进程也算进来。"""
    try:
        name = (proc.info.get("name") or "").lower()
        if any(name == n or name.startswith(n + ".") or name.startswith(n + "-")
               for n in needles):
            return True
        cmd = " ".join(proc.info.get("cmdline") or []).lower()
        if any(m in cmd for m in _CMD_MARKERS):
            return True
        return any(r in name for r in _RUNTIMES) and any(n in cmd for n in needles)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def find_watched(needles: tuple[str, ...] = ("claude",)) -> dict[int, str]:
    """找出需要监控的进程：默认是名字或命令行里带 claude 的进程。
    Claude Code 跑在 node.exe 里，所以必须看命令行。"""
    out: dict[int, str] = {}
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        if _matches(p, needles):
            out[p.info["pid"]] = p.info.get("name") or "?"
    return out


def scan(state: NetState, watched: dict[int, str] | None = None) -> list[Leak]:
    """扫描本机全部 TCP 连接，返回泄漏列表。

    不再按进程白名单过滤——检测范围就是所有进程。
    `watched` 只用于给已知进程提供名字，不参与筛选。
    """
    if not state.enforcing:
        return []

    leaks: list[Leak] = []
    seen: set[tuple] = set()

    try:
        conns = psutil.net_connections(kind="tcp")
    except (psutil.AccessDenied, OSError):
        return []

    for c in conns:
        if not c.raddr:
            continue
        pid = c.pid or 0
        rip, rport = c.raddr[0], c.raddr[1]
        lip = c.laddr[0] if c.laddr else ""
        reason = classify(lip, rip, rport, state)
        if not reason:
            continue

        key = (pid, lip, c.laddr[1] if c.laddr else 0, rip, rport)
        if key in seen:
            continue
        seen.add(key)

        leaks.append(Leak(
            pid=pid,
            proc=(watched or {}).get(pid) or _proc_name(pid),
            local=f"{lip}:{c.laddr[1] if c.laddr else 0}",
            remote=f"{rip}:{rport}",
            reason=reason,
        ))
    return leaks


def public_connections(pid: int | None = None) -> list[tuple[int, str, str]]:
    """列出公网连接（可选按 pid 过滤）。冻结某个进程时用它一次性清空其外联。"""
    out: list[tuple[int, str, str]] = []
    try:
        conns = psutil.net_connections(kind="tcp")
    except (psutil.AccessDenied, OSError):
        return out
    for c in conns:
        if not c.raddr:
            continue
        if pid is not None and c.pid != pid:
            continue
        if not is_public(c.raddr[0]):
            continue
        lip = c.laddr[0] if c.laddr else "0.0.0.0"
        lport = c.laddr[1] if c.laddr else 0
        out.append((c.pid or 0, f"{lip}:{lport}",
                    f"{c.raddr[0]}:{c.raddr[1]}"))
    return out


# 合规（放行）的细分原因 —— 必须能解释"为什么放"，否则用户没法验证
ALLOW_REASONS = {
    "loopback": "目标是本机回环",
    "fake_ip": "TUN 的 fake-ip 段，已被隧道接管",
    "lan": "非公网地址（内网 / 链路本地）",
    "proxy_self": "代理客户端自身的上游出口",
    "via_tun": "TUN 全局接管，流量已进隧道",
    "proxy_off": "代理与 TUN 均未开启，不做要求",
}

# reason → 三态结论
VERDICT_OF = {
    "proxy_bypass": Verdict.BLOCK,
    "tun_idle": Verdict.BLOCK,
    "pac_unverifiable": Verdict.WARN,
}

# 代理客户端进程名特征：它的公网连接天生直连，不算绕过
_PROXY_PROC = ("mihomo", "clash", "sing-box", "singbox", "v2ray", "xray",
               "nekoray", "surge", "hiddify", "shadowrocket", "trojan",
               "wintun", "wireguard", "openvpn", "tailscale")


def judge(local_ip: str, remote_ip: str, remote_port: int, state,
          proc: str = "") -> tuple:
    """返回 (verdict, reason, detail)。三条路径都必须给出可读理由。"""
    pl = (proc or "").lower()
    known_proxy = any(k in pl for k in _PROXY_PROC)

    def allow(reason: str):
        return Verdict.ALLOW, reason, ALLOW_REASONS[reason]

    # —— 放行类：先排除掉不该管的 ——
    if is_loopback(remote_ip):
        return allow("loopback")
    if _in_bench(remote_ip):
        return allow("fake_ip")
    if not is_public(remote_ip):
        return allow("lan")
    if known_proxy:
        # 代理软件自己连上游，本来就必须直连，拦它等于自己掐断隧道
        return allow("proxy_self")
    if not state.enforcing:
        return allow("proxy_off")

    # —— 公网连接：判定是否绕过 ——
    reason = classify(local_ip, remote_ip, remote_port, state)
    if reason is None:
        # classify 认为合规，唯一情形是 TUN 已全局接管
        return allow("via_tun")

    verdict = VERDICT_OF.get(reason, Verdict.WARN)
    detail = REASONS.get(reason, ("", reason))[1]
    return verdict, reason, detail
