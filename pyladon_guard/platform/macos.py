"""macOS 实现。

解析逻辑写成纯函数（parse_scutil_*），可以在 Windows 上用固定样本测；
只有执行 `scutil` 的那两层是平台绑定的，因此未在真机上验证的部分被压到最小。
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .base import Platform, ProxyState, parse_proxy_server

# scutil --proxy 里这些字段代表"某个协议开了代理"
_SWITCH_KEYS = ("HTTPEnable", "HTTPSEnable", "SOCKSEnable",
                "ProxyAutoConfigEnable")

_UNTESTED = "（macOS 实现未在真机验证，见 README 待验证项）"


def parse_scutil_proxy(text: str) -> ProxyState:
    """解析 `scutil --proxy` 的 plist 文本输出。"""
    st = ProxyState()
    depth = 0
    kv: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.endswith("{"):
            depth += 1
            continue
        if line.startswith("}"):
            depth -= 1
            continue
        if depth > 1:          # 数组内部（ExceptionsList）跳过
            continue
        m = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m:
            kv[m.group(1)] = m.group(2).strip()

    st.raw = kv
    st.enabled = any(kv.get(k) == "1" for k in _SWITCH_KEYS)

    host = kv.get("HTTPSProxy") or kv.get("HTTPProxy") or kv.get("SOCKSProxy")
    port = kv.get("HTTPSPort") or kv.get("HTTPPort") or kv.get("SOCKSPort")
    if host:
        st.server = f"{host}:{port}" if port else host
    st.host, st.port = parse_proxy_server(st.server)

    if kv.get("ProxyAutoConfigEnable") == "1":
        st.pac_url = kv.get("ProxyAutoConfigURLString") or None

    # ExceptionsList 在数组里，单独抓一遍（不参与上面的 kv）
    exc = re.findall(r"^\s*\d+\s*:\s*(.+)$", text, re.MULTILINE)
    st.bypass = ";".join(x.strip() for x in exc if x.strip())
    return st


def parse_scutil_dns(text: str) -> dict[str, list[str]]:
    """解析 `scutil --dns`，返回 {接口名或 resolver#N: [DNS...]}。"""
    out: dict[str, list[str]] = {}
    blocks = re.split(r"^resolver #\d+", text, flags=re.MULTILINE)
    for i, blk in enumerate(blocks[1:], start=1):
        key = ""
        m = re.search(r"if_index\s*:\s*\d+\s*\(([^)]+)\)", blk)
        if m:
            key = m.group(1).strip()
        servers = re.findall(r"^\s*nameserver\[\d+\]\s*:\s*(\S+)",
                             blk, re.MULTILINE)
        if not key:
            key = f"resolver#{i}"
        if servers:
            out.setdefault(key, []).extend(servers)
    return out


def _run(cmd: list[str], timeout: float = 8.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=timeout)
        return r.stdout or ""
    except (subprocess.SubprocessError, OSError):
        return ""


class MacOSPlatform(Platform):
    name = "macos"

    def app_dir(self) -> Path:
        return Path(os.path.expanduser("~/Library/Application Support/pyladon"))

    def read_proxy(self) -> ProxyState:
        return parse_scutil_proxy(_run(["scutil", "--proxy"]))

    def read_dns(self) -> dict[str, list[str]]:
        return parse_scutil_dns(_run(["scutil", "--dns"]))

    def can_kill(self) -> bool:
        # macOS 没有等价的"删单条连接"API。
        # pfctl -k <host> 可杀状态，但要 root 且会波及同主机的其它程序。
        return False

    def kill_connection(self, local: str, remote: str) -> tuple[bool, str]:
        return False, "macOS 不支持删除单条 TCP 连接" + _UNTESTED

    def is_admin(self) -> bool:
        try:
            return os.geteuid() == 0
        except AttributeError:
            return False

    def notify(self, title: str, body: str) -> bool:
        def esc(s: str) -> str:
            return s.replace("\\", "\\\\").replace('"', '\\"')
        script = (f'display notification "{esc(body)}" '
                  f'with title "{esc(title)}"')
        try:
            r = subprocess.run(["osascript", "-e", script],
                               capture_output=True, timeout=8)
            return r.returncode == 0
        except (subprocess.SubprocessError, OSError):
            return False

    def env_hint(self, base_url: str) -> tuple[str, str]:
        return (f"export ANTHROPIC_BASE_URL={base_url}",
                f"环境变量 ANTHROPIC_BASE_URL 设为 {base_url}")
