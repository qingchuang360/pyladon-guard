"""Windows 实现：注册表读代理、PowerShell 读 DNS、SetTcpEntry 断连接、WinRT toast。"""
from __future__ import annotations

import ctypes
import os
import socket
import struct
import subprocess
from ctypes import wintypes
from pathlib import Path
from xml.sax.saxutils import escape

from .base import Platform, ProxyState, parse_proxy_server

PROXY_KEY = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

MIB_TCP_STATE_DELETE_TCB = 12

_ERROR_TEXT = {
    0: "ok",
    5: "拒绝访问（需要管理员权限）",
    67: "找不到网络名",
    87: "参数错误（连接可能已关闭）",
    317: "找不到 MIB 条目（连接已不存在）",
}

# 中文系统的控制台默认输出 GBK，必须先钉成 UTF-8 再解析 JSON
_PS_DNS = (
    "$OutputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "Get-DnsClientServerAddress -AddressFamily IPv4 | "
    "Select-Object InterfaceAlias,ServerAddresses | ConvertTo-Json -Compress"
)

# PowerShell 自身的 AppUserModelID，不改注册表也能弹 toast
_TOAST_APP_ID = (r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}"
                 r"\WindowsPowerShell\v1.0\powershell.exe")

_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] > $null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($env:PYLADON_TOAST_XML)
$toast = New-Object Windows.UI.Notifications.ToastNotification $doc
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:PYLADON_APP_ID).Show($toast)
"""


class MIB_TCPROW(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
    ]


class WindowsPlatform(Platform):
    name = "windows"

    def __init__(self):
        self._iphlp = None

    # ---------- 路径 ----------
    def app_dir(self) -> Path:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(base) / "pyladon"

    # ---------- 代理 ----------
    def read_proxy(self) -> ProxyState:
        import winreg
        st = ProxyState()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PROXY_KEY) as k:
                def q(name):
                    try:
                        return winreg.QueryValueEx(k, name)[0]
                    except FileNotFoundError:
                        return None
                st.raw = {
                    "ProxyEnable": q("ProxyEnable"),
                    "ProxyServer": q("ProxyServer"),
                    "ProxyOverride": q("ProxyOverride"),
                    "AutoConfigURL": q("AutoConfigURL"),
                }
        except OSError:
            return st

        st.enabled = bool(st.raw.get("ProxyEnable"))
        st.server = st.raw.get("ProxyServer") or None
        st.pac_url = st.raw.get("AutoConfigURL") or None
        st.bypass = st.raw.get("ProxyOverride") or ""
        st.host, st.port = parse_proxy_server(st.server)
        if st.enabled and not st.server and not st.pac_url:
            st.enabled = False
        return st

    # ---------- DNS ----------
    def read_dns(self, timeout: float = 8.0) -> dict[str, list[str]]:
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-WindowStyle", "Hidden", "-Command", _PS_DNS],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout,
                creationflags=self.no_window(),
            )
            out_txt = (r.stdout or "").strip()
            if r.returncode != 0 or not out_txt:
                return {}
            raw = __import__("json").loads(out_txt)
        except (subprocess.SubprocessError, OSError, ValueError):
            return {}

        if isinstance(raw, dict):
            raw = [raw]

        out: dict[str, list[str]] = {}
        for item in raw:
            alias = (item.get("InterfaceAlias") or "").strip()
            servers = item.get("ServerAddresses") or []
            if isinstance(servers, str):
                servers = [servers]
            servers = [s for s in servers if s]
            if alias and servers:
                out[alias] = servers
        return out

    # ---------- 连接控制 ----------
    def _iphlpapi(self):
        if self._iphlp is None:
            lib = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
            lib.SetTcpEntry.argtypes = [ctypes.POINTER(MIB_TCPROW)]
            lib.SetTcpEntry.restype = wintypes.ULONG
            self._iphlp = lib
        return self._iphlp

    def can_kill(self) -> bool:
        return True

    def is_admin(self) -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def kill_connection(self, local: str, remote: str) -> tuple[bool, str]:
        try:
            lip, lport = local.rsplit(":", 1)
            rip, rport = remote.rsplit(":", 1)
            row = MIB_TCPROW(
                MIB_TCP_STATE_DELETE_TCB,
                struct.unpack("<L", socket.inet_aton(lip))[0],
                socket.htons(int(lport) & 0xFFFF),
                struct.unpack("<L", socket.inet_aton(rip))[0],
                socket.htons(int(rport) & 0xFFFF),
            )
        except (ValueError, OSError) as e:
            return False, f"地址解析失败：{e}（IPv6 暂不支持）"

        rc = self._iphlpapi().SetTcpEntry(ctypes.byref(row))
        if rc == 0:
            return True, "ok"
        return False, _ERROR_TEXT.get(rc, f"SetTcpEntry 失败，错误码 {rc}")

    # ---------- 通知 ----------
    def notify(self, title: str, body: str, timeout: float = 8.0) -> bool:
        xml = ('<toast duration="short"><visual>'
               '<binding template="ToastGeneric">'
               f"<text>{escape(title)}</text><text>{escape(body)}</text>"
               "</binding></visual></toast>")
        try:
            env = dict(os.environ)
            env["PYLADON_TOAST_XML"] = xml
            env["PYLADON_APP_ID"] = _TOAST_APP_ID
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-WindowStyle", "Hidden", "-Command", _TOAST_PS],
                env=env, capture_output=True, timeout=timeout,
                creationflags=self.no_window(),
            )
            return r.returncode == 0
        except (subprocess.SubprocessError, OSError):
            return False

    def no_window(self) -> int:
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def env_hint(self, base_url: str) -> tuple[str, str]:
        return (f"set ANTHROPIC_BASE_URL={base_url}",
                f"环境变量 ANTHROPIC_BASE_URL 设为 {base_url}")
