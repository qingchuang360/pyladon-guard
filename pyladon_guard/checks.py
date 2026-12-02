"""环境风险自检：按 L0–L6 分层，权重打分，给出风险等级与处置优先级。

与 connwatch 的分工：
  connwatch  回答「这条连接走没走代理」——实时、逐条
  本模块     回答「这台机器像不像被改过」——周期、整机、可打分

原则：
  · 只有**本机能客观测量**的项才计入分数；测不了的标未测，不猜
  · 自评项（L0/L4/L5/L6）单独列出，不计分，避免「自己给自己打分」污染结论
  · 单项异常降级为未测，绝不影响其它项
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import leaks as L
from . import profiles
from . import regions
from .netmode import MODE_OFF, MODE_TUN, MODE_TUN_PROXY, NetState
from .platform import current as _platform

OK, WARN, RISK, UNKNOWN = "ok", "warn", "risk", "unknown"
_RANK = {OK: 0, UNKNOWN: 1, WARN: 2, RISK: 3}
# 打分时 warn 记一半多一点，与旧版报告口径一致
_FACTOR = {RISK: 1.0, WARN: 0.55, OK: 0.0, UNKNOWN: 0.0}

OFFICIAL_HOSTS = ("api.anthropic.com", "anthropic.com")

CATS = [
    {"id": "l0", "code": "L0", "name": "主体与地区资格",
     "desc": "准入层，无法从本机客观判定，仅自评"},
    {"id": "l1", "code": "L1", "name": "网络出口与 IP",
     "desc": "出口是否经过代理、DNS 与 hosts 有无被动过"},
    {"id": "l2", "code": "L2", "name": "环境指纹",
     "desc": "时区、语言、硬件，本机可实测"},
    {"id": "l3", "code": "L3", "name": "客户端与通道",
     "desc": "环境变量、Claude 配置、客户端与权限"},
    {"id": "l4", "code": "L4", "name": "支付链路",
     "desc": "涉支付凭证，工具不应触碰，仅自评"},
    {"id": "l5", "code": "L5", "name": "使用行为",
     "desc": "额度节奏与并发，需结合日志，仅自评"},
    {"id": "l6", "code": "L6", "name": "账号关联",
     "desc": "关系图谱上的连坐风险，仅自评"},
]

# 上限 → 等级名，与旧版报告一致
LEVELS = [(19, "低风险"), (44, "中等风险"), (69, "高风险"), (100, "极高风险")]

# 隔离层级（与《隔离方案设计》一致）：一条结论能被哪一层消除
ISO_LEVELS = [
    {"id": "L0", "name": "配置隔离", "hint": "独立目录 / 凭据"},
    {"id": "L1", "name": "出口绑定", "hint": "网络 / DNS / IPv6"},
    {"id": "L2", "name": "身份补丁", "hint": "用户态一致性"},
    {"id": "L3", "name": "机器隔离", "hint": "VM / 独立账户"},
]

# 主分类：问题域（页面按这个分组，避免与隔离层级同名）
GROUPS = [
    {"id": "net", "name": "出口与解析", "hint": "流量从哪出去、解析归谁"},
    {"id": "ident", "name": "身份与硬件", "hint": "客户端能看到的机器标识"},
    {"id": "locale", "name": "区域与时间", "hint": "时区、语言、时钟是否自洽"},
    {"id": "client", "name": "客户端与配置", "hint": "端点、配置目录、版本"},
    {"id": "run", "name": "运行条件", "hint": "权限与代理客户端"},
]

# 性质：现状只是「能被看到什么」，不代表安全
NATURES = {
    "inventory": "现状",
    "risk": "风险",
    "capability": "能力",
}

# 观测面（对应设计文档 §03 可观测清单）
SURFACES = {
    "process": "进程环境",
    "config": "配置与凭据",
    "system": "系统标识",
    "locale": "区域与语言",
    "files": "文件痕迹",
    "network": "网络层",
    "transport": "传输层",
}


@dataclass
class Ctx:
    state: NetState | None = None
    timeout: float = 5.0
    extra: dict = field(default_factory=dict)
    profile: profiles.Profile = field(
        default_factory=lambda: profiles.load(profiles.DEFAULT_ID))
    # 地区基线：由 Guard 按设置解析后传入；为 None 时按本机推断
    region: regions.Region | None = None
    region_source: str = "auto"


# ---------------- 工具 ----------------

def _hosts_path() -> Path:
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return Path(root) / "System32" / "drivers" / "etc" / "hosts"
    return Path("/etc/hosts")


def parse_hosts(text: str) -> list[tuple[str, str]]:
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            out.append((parts[0], parts[1].lower()))
    return out


def _http_date_skew(timeout: float = 4.0) -> int | None:
    req = urllib.request.Request("https://api.ipify.org", method="HEAD",
                                 headers={"User-Agent": "pyladon-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            date = r.headers.get("Date")
    except Exception:
        return None
    if not date:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return int(time.time() - parsedate_to_datetime(date).timestamp())
    except Exception:
        return None


def _client_settings(profile: profiles.Profile) -> tuple[dict, Path | None]:
    """读客户端配置。只取 base_url / proxy 这类字段，不碰凭证。

    不同产品的配置目录与文件名不同（~/.claude/settings.json、
    ~/.codex/config.toml…），统一由档案声明。目前只解析 JSON，
    TOML 之类的读不到就当作"没有配置"，不猜。
    """
    for name in profile.config_files:
        p = profile.config_path / name
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data, p
    return {}, None


def _utc_offset() -> float:
    """当前 UTC 偏移（含夏令时），保留一位小数。"""
    from datetime import datetime
    off = datetime.now().astimezone().utcoffset()
    return round(off.total_seconds() / 3600.0, 1) if off else 0.0


def _fmt_utc(h: float) -> str:
    return f"UTC{h:+g}" if h else "UTC+0"


def _locale_name() -> str:
    if sys.platform == "win32":
        import ctypes
        buf = ctypes.create_unicode_buffer(85)
        if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):
            return buf.value
    import locale
    return locale.getdefaultlocale()[0] or ""


def _tz_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation") as k:
                return str(winreg.QueryValueEx(k, "TimeZoneKeyName")[0])
        except OSError:
            return ""
    return time.tzname[0] if time.tzname else ""


# ---------------- L1 网络出口 ----------------

def check_proxy(c: Ctx) -> tuple:
    st = c.state
    if st is None:
        return UNKNOWN, "未取得网络状态", ""
    if st.mode == MODE_OFF:
        return WARN, "系统代理与 TUN 均未开启，本机流量直连", \
            "如需降低关联风险，请开启系统代理或 TUN"
    if st.enforcing and st.mode in (MODE_TUN, MODE_TUN_PROXY) \
            and not st.tun_takes_traffic:
        return RISK, "TUN 网卡存在但未接管流量", \
            "重启代理客户端，确认 TUN 处于接管状态"
    return OK, f"出口模式 {st.mode}，出口 {st.egress_ip or '未知'}", ""


def check_dns(c: Ctx) -> tuple:
    st = c.state
    if st is None or not st.enforcing:
        return UNKNOWN, "未开启代理，不做 DNS 判定", ""
    from . import netmode, sysprobe
    dns = sysprobe.read_dns()
    if not dns:
        return UNKNOWN, "读取不到 DNS 配置", ""
    tun_names = {a.name for a in netmode.list_adapters() if a.is_tun}
    tun_ifaces = [n for n in dns if n in tun_names]
    physical = {k: v for k, v in dns.items() if k not in tun_names}
    if tun_ifaces and physical:
        sample = "；".join(f"{k}:{','.join(v[:2])}"
                           for k, v in list(physical.items())[:2])
        return WARN, f"TUN 生效，但 DNS 仍配置在物理网卡（{sample}）", \
            "在代理客户端里开启 TUN 的 DNS 接管，或清空物理网卡的手填 DNS"
    return OK, f"DNS 来自 {len(dns)} 个接口", ""


def check_hosts(c: Ctx) -> tuple:
    p = _hosts_path()
    try:
        entries = parse_hosts(p.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return UNKNOWN, f"读不到 {p}", ""
    if not entries:
        return OK, "hosts 无自定义条目", ""
    keys = tuple(c.profile.hosts_patterns) + ("api.",)
    risky = [(ip, h) for ip, h in entries if any(k in h for k in keys)]
    if risky:
        sample = "；".join(f"{h}→{ip}" for ip, h in risky[:3])
        return RISK, f"hosts 中存在指向官方域名的条目：{sample}", \
            "确认是否为企业代理或劫持；非本人添加请立即删除并重置 DNS"
    sample = "；".join(f"{h}→{ip}" for ip, h in entries[:3])
    return WARN, f"hosts 有 {len(entries)} 条自定义记录（{sample}）", \
        "如非本人配置，建议清理"


# ---------------- L2 环境指纹 ----------------

def check_region(c: Ctx) -> tuple:
    """声明地区 vs 本机事实：时区先对齐，时区与语言同时偏离才算高风险。

    这一项是「防封」的主判据：平台不看你说自己在哪里，只看环境事实。
    """
    r = c.region
    if r is None:
        r, src = regions.infer(_utc_offset(), _tz_name())
        c.region, c.region_source = r, "auto"
    off = _utc_offset()
    tz_ok = regions.tz_match(r, off)
    try:
        loc = _locale_name()
    except Exception:
        loc = ""
    lang_ok = regions.lang_match(r, loc) if loc else True
    src_txt = "手动设定" if c.region_source == "user" else "按本机推断"
    utc_txt = (_fmt_utc(r.utc[0]) if len(r.utc) == 1
               else f"{_fmt_utc(min(r.utc))}…{_fmt_utc(max(r.utc))}")
    base = f"基准 {r.name}（{utc_txt}）· 本机 {_fmt_utc(off)}"
    if tz_ok and lang_ok:
        return OK, base + f"（{src_txt}）", ""
    if not tz_ok and not lang_ok:
        return RISK, base + f"，时区与系统语言都不符合（{src_txt}）", \
            "时区、语言、出口应指向同一地区。三者不一致时，只改代理是没用的"
    if not tz_ok:
        return WARN, base + f"，时区不符合（{src_txt}）", r.tip
    return WARN, base + f"，系统语言 {loc or '未知'} 不是该地区常用语言", \
        f"{r.name}常用语言：{'/'.join(r.langs)}；语言与地区不一致是常见矛盾信号"


def check_tz(c: Ctx) -> tuple:
    """时区名、UTC 偏移、进程级 TZ 三者是否自洽。"""
    tz = _tz_name()
    env_tz = os.environ.get("TZ", "")
    if not tz and not env_tz:
        return UNKNOWN, "读不到系统时区", ""
    off = -time.timezone // 3600
    detail = f"{tz or '未知'} · UTC{off:+d}"
    if env_tz:
        return WARN, detail + f"，且存在进程级 TZ={env_tz}", \
            "确认 TZ 是你自己设的；进程级覆盖最容易暴露环境不一致"
    if abs(off) > 14:
        return WARN, detail + "（偏移异常）", "检查系统时区设置"
    return OK, detail, ""


def check_lang(c: Ctx) -> tuple:
    try:
        loc = _locale_name()
    except Exception:
        loc = ""
    if not loc:
        return UNKNOWN, "读不到系统 locale", ""
    r = c.region
    if r is not None:
        if regions.lang_match(r, loc):
            return OK, f"locale {loc}，符合 {r.short} 常用语言", ""
        return WARN, f"locale {loc}，{r.name}常用 {'/'.join(r.langs)}", \
            "系统语言与声明地区不一致；改成当地语言能减少环境矛盾"
    lang = loc.split("-")[0].lower()
    tz = _tz_name().lower()
    cn_tz = any(k in tz for k in ("china", "shanghai", "chongqing", "urumqi"))
    if lang == "zh" and tz and not cn_tz and "taipei" not in tz:
        return WARN, f"locale {loc}，但时区 {tz}", \
            "语言与时区不一致是常见的环境矛盾信号，确认是否为有意设置"
    return OK, f"locale {loc}", ""


def check_hw(c: Ctx) -> tuple:
    import psutil
    cores = psutil.cpu_count(logical=True) or 0
    gb = round(psutil.virtual_memory().total / 1024 ** 3, 1)
    detail = f"{cores} 核 / {gb} GB"
    if cores and cores <= 2:
        return WARN, detail, "配置偏低，多开客户端时容易触发异常行为"
    return OK, detail, ""


def check_screen(c: Ctx) -> tuple:
    if sys.platform != "win32":
        return UNKNOWN, "仅 Windows 可读", ""
    try:
        import ctypes
        u = ctypes.windll.user32
        w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        if not w or not h:
            return UNKNOWN, "读不到分辨率", ""
        return OK, f"{w}×{h}", ""
    except Exception:
        return UNKNOWN, "读不到分辨率", ""


def check_auto(c: Ctx) -> tuple:
    """自动化 / 虚拟化特征：不是罪证，只是「这台机器不像日常机」。"""
    marks = []
    for k in ("SELENIUM", "WEBDRIVER", "PYTEST_CURRENT_TEST", "CI"):
        if os.environ.get(k):
            marks.append(f"环境变量 {k}")
    try:
        import psutil
        for p in psutil.process_iter(["name"]):
            n = (p.info.get("name") or "").lower()
            if any(k in n for k in ("vmware", "vboxservice", "vmtoolsd",
                                    "qemu", "virtualbox")):
                marks.append(n)
                break
    except Exception:
        pass
    if marks:
        return WARN, "检测到自动化 / 虚拟化特征：" + "、".join(marks[:3]), \
            "如非有意为之，建议在真实设备上使用"
    return OK, "未见自动化 / 虚拟化特征", ""


# ---------------- L3 客户端与通道 ----------------

def check_env(c: Ctx) -> tuple:
    for key in c.profile.env_keys:
        base = os.environ.get(key, "")
        if not base:
            continue
        host = urllib.parse.urlsplit(base).hostname or base
        if any(h.endswith(host) or h in host for h in c.profile.official_hosts):
            return OK, f"{key} 指向官方（{host}）", ""
        return RISK, f"{key} 指向非官方地址：{base}", \
            "确认这是你信任的中转；非本人设置请立即清除该环境变量"
    return OK, "未设置 " + " / ".join(c.profile.env_keys), ""


def check_claude_config(c: Ctx) -> tuple:
    cfg, path = _client_settings(c.profile)
    if not cfg:
        return OK, f"未发现 {c.profile.config_dir} 下的配置（或无法解析）", ""
    env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    base = ""
    for key in c.profile.env_keys:
        base = str(env.get(key) or cfg.get(key) or "")
        if base:
            break
    base = base or str(cfg.get("base_url") or "")
    proxy = str(cfg.get("proxy") or env.get("HTTPS_PROXY") or "")
    if base and not any(h in base for h in c.profile.official_hosts):
        return RISK, f"配置里的 base_url 为 {base}", \
            "确认该地址可信；只读检查，未读取任何 token"
    if proxy:
        return WARN, f"配置指定了代理 {proxy}", "确认代理地址是你自己的"
    return OK, "未见异常端点（未读取凭证）", ""


def check_relay(c: Ctx) -> tuple:
    import psutil
    hits = set()
    for p in psutil.process_iter(["name"]):
        n = (p.info.get("name") or "").lower()
        if any(k in n for k in L._PROXY_PROC):
            hits.add(p.info["name"])
    if not hits:
        return OK, "未发现代理客户端进程", ""
    return OK, "检测到代理客户端：" + "、".join(sorted(hits)[:4]), ""


def check_cli(c: Ctx) -> tuple:
    try:
        r = subprocess.run([c.profile.cli, "--version"], capture_output=True,
                           text=True, timeout=8,
                           creationflags=_platform().no_window())
        out = (r.stdout or r.stderr or "").strip().splitlines()
        if r.returncode == 0 and out:
            return OK, f"CLI {out[0][:60]}", ""
        return UNKNOWN, f"{c.profile.cli} 命令存在但未返回版本", ""
    except FileNotFoundError:
        return UNKNOWN, f"未检测到 {c.profile.cli} 命令（可能不在 PATH）", ""
    except (subprocess.SubprocessError, OSError):
        return UNKNOWN, f"执行 {c.profile.cli} --version 失败", ""


def check_admin(c: Ctx) -> tuple:
    if _platform().is_admin():
        return OK, "已以管理员运行，可断开违规连接", ""
    return WARN, "非管理员运行：只能检测，不能断开连接", \
        "如需强制拦截，请以管理员身份启动 Pyladon"


def check_clock(c: Ctx) -> tuple:
    skew = _http_date_skew(timeout=c.timeout)
    if skew is None:
        return UNKNOWN, "取不到服务器时间（无网络或被拦）", ""
    if abs(skew) >= 1800:
        return RISK, f"本机时间与服务器相差 {skew}s", \
            "校准系统时间；大幅偏差会导致签名与证书校验异常"
    if abs(skew) >= 300:
        return WARN, f"本机时间与服务器相差 {skew}s", "建议开启系统自动对时"
    return OK, f"时间偏差 {skew}s", ""




def _machine_id() -> tuple[str, str]:
    """读整机唯一标识。只读，不上传。"""
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Cryptography") as k:
                return str(winreg.QueryValueEx(k, "MachineGuid")[0]), "MachineGuid"
        if sys.platform == "darwin":
            r = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                               capture_output=True, text=True, timeout=5)
            for line in (r.stdout or "").splitlines():
                if "IOPlatformUUID" in line:
                    return line.split("=")[-1].strip().strip('"'), "IOPlatformUUID"
            return "", "IOPlatformUUID"
        return Path("/etc/machine-id").read_text(encoding="utf-8").strip(), "machine-id"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "", ""


def _global_ipv6() -> list[str]:
    """列出非回环、非链路本地的 IPv6 地址。"""
    try:
        import psutil
        out = []
        for _name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family != socket.AF_INET6:
                    continue
                ip = (a.address or "").split("%")[0]
                if not ip or ip in ("::1",):
                    continue
                if ip.lower().startswith(("fe80", "fd", "fc")):
                    continue
                out.append(ip)
        return out
    except Exception:
        return []


def _macs() -> list[str]:
    try:
        import psutil
        out = []
        for _name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == getattr(psutil, "AF_LINK", -1) and a.address:
                    mac = a.address.replace("-", ":").upper()
                    if mac and mac != "00:00:00:00:00:00":
                        out.append(mac)
        return out
    except Exception:
        return []


def _mask(v: str, keep: int = 8) -> str:
    return (v[:keep] + "…") if len(v) > keep else v


# ---------------- L0 配置隔离 ----------------

def check_cfgdir(c: Ctx) -> tuple:
    """客户端配置目录是否被隔离。这是 L0 唯一的开关。"""
    key = c.profile.config_env
    if not key:
        return UNKNOWN, "该产品未声明配置目录变量", ""
    val = os.environ.get(key, "")
    default = c.profile.config_path
    if not val:
        return WARN, f"未设置 {key}，使用默认目录 {default}", \
            f"为每个环境设置独立的 {key}，否则凭据与会话历史会共享"
    try:
        same = Path(val).expanduser().resolve() == default.resolve()
    except (OSError, ValueError):
        same = False
    if same:
        return WARN, f"{key} 指向默认目录 {val}", \
            "换一个独立目录，指向默认值等于没隔离"
    return OK, f"{key} = {val}", ""


# ---------------- 系统标识 ----------------

def check_pii(c: Ctx) -> tuple:
    """主机名与家目录里是否带出真实姓名。两处同源，合并判。"""
    h = socket.gethostname() or ""
    home = str(Path.home())
    bad = []
    if h and any(ord(ch) > 127 for ch in h):
        bad.append(f"主机名 {h}")
    if any(ord(ch) > 127 for ch in home):
        bad.append(f"用户目录 {home}")
    if bad:
        return WARN, "含非 ASCII：" + "；".join(bad), \
            "名称会进入会话与日志，可能带出真实姓名，建议改成中性名称"
    if not h:
        return UNKNOWN, "读不到主机名", ""
    return OK, f"主机名 {h} · 用户目录 {home}", ""


def check_hwid(c: Ctx) -> tuple:
    """整机标识与网卡地址：只记录「可读性」，不代表安全。"""
    mid, src = _machine_id()
    macs = _macs()
    if not mid and not macs:
        return UNKNOWN, "读不到整机标识与网卡地址", ""
    parts = []
    if mid:
        parts.append(f"{src} {_mask(mid)}")
    if macs:
        parts.append(f"{len(macs)} 个网卡 {_mask(macs[0], 8)}")
    return OK, " · ".join(parts) + "（可读）", ""


# ---------------- 网络层 ----------------

def check_ipv6(c: Ctx) -> tuple:
    ips = _global_ipv6()
    if not ips:
        return OK, "未发现公网 IPv6 地址", ""
    st = c.state
    sample = "、".join(ips[:2])
    if st is not None and st.enforcing:
        return WARN, f"存在 {len(ips)} 个公网 IPv6（{sample}），而代理多为 v4", \
            "在系统或代理客户端关闭 IPv6，避免 v6 绕过分流"
    return OK, f"存在 {len(ips)} 个公网 IPv6（{sample}）", ""


def check_proxyenv(c: Ctx) -> tuple:
    keys = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy",
            "http_proxy", "all_proxy")
    found = {k: os.environ[k] for k in keys if os.environ.get(k)}
    if not found:
        return OK, "未设置代理环境变量", ""
    sample = next(iter(found.items()))
    st = c.state
    proxy = getattr(st, "proxy", None) if st is not None else None
    server = getattr(proxy, "server", "") or ""
    if proxy is not None and getattr(proxy, "enabled", False) and server \
            and server in sample[1]:
        return OK, f"{sample[0]} 与系统代理一致", ""
    if proxy is None or not getattr(proxy, "enabled", False):
        return WARN, f"存在代理环境变量 {sample[0]}={sample[1]}，但系统代理未开启", \
            "环境变量只影响部分程序；两套并存时子进程可能走错出口，建议统一由系统/TUN 接管"
    return WARN, f"代理环境变量 {sample[0]}={sample[1]} 与系统代理（{server}）不一致", \
        "确认哪一套是你要的出口；不一致会让子进程绕过预期路径"


# ---------------- 配置与身份 ----------------

def check_gitid(c: Ctx) -> tuple:
    try:
        r = subprocess.run(["git", "config", "--global", "user.email"],
                           capture_output=True, text=True, timeout=5,
                           creationflags=_platform().no_window())
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN, "未检测到 git 或读取失败", ""
    email = (r.stdout or "").strip()
    if not email:
        return OK, "未设置全局 git 身份", ""
    return OK, f"全局 git 身份 {email}", ""


# ---------------- 目录 ----------------

CHECKS = [
    # —— 出口与解析（L1）——
    {"id": "proxy", "cat": "l1", "group": "net", "nature": "risk",
     "name": "系统代理配置", "w": 8, "iso": "L1", "surface": "network",
     "fn": check_proxy},
    {"id": "dns", "cat": "l1", "group": "net", "nature": "risk",
     "name": "DNS 归属", "w": 7, "iso": "L1", "surface": "network",
     "fn": check_dns},
    {"id": "hosts", "cat": "l1", "group": "net", "nature": "risk",
     "name": "hosts 条目", "w": 6, "iso": "L1", "surface": "network",
     "fn": check_hosts},
    {"id": "ipv6", "cat": "l1", "group": "net", "nature": "risk",
     "name": "公网 IPv6", "w": 5, "iso": "L1", "surface": "network",
     "fn": check_ipv6},
    {"id": "proxyenv", "cat": "l1", "group": "net", "nature": "risk",
     "name": "代理环境变量", "w": 4, "iso": "L1", "surface": "network",
     "fn": check_proxyenv},

    # —— 身份与硬件（L2 / L3）——
    {"id": "pii", "cat": "l2", "group": "ident", "nature": "risk",
     "name": "名称与路径中的个人信息", "w": 4, "iso": "L2",
     "surface": "files", "fn": check_pii},
    {"id": "hwid", "cat": "l2", "group": "ident", "nature": "inventory",
     "name": "硬件标识暴露面", "w": 4, "iso": "L3", "surface": "system",
     "fn": check_hwid},
    {"id": "hw", "cat": "l2", "group": "ident", "nature": "inventory",
     "name": "硬件资源", "w": 1, "iso": "L3", "surface": "system",
     "fn": check_hw},
    {"id": "screen", "cat": "l2", "group": "ident", "nature": "inventory",
     "name": "屏幕分辨率", "w": 1, "iso": "L3", "surface": "system",
     "fn": check_screen},
    {"id": "auto", "cat": "l2", "group": "ident", "nature": "risk",
     "name": "自动化环境特征", "w": 4, "iso": "L2", "surface": "system",
     "fn": check_auto},

    # —— 区域与时间（L2 / L3）——
    {"id": "region", "cat": "l2", "group": "locale", "nature": "risk",
     "name": "地区与声明一致性", "w": 9, "iso": "L0", "surface": "locale",
     "fn": check_region},
    {"id": "tz", "cat": "l2", "group": "locale", "nature": "risk",
     "name": "时区自洽", "w": 6, "iso": "L2", "surface": "locale",
     "fn": check_tz},
    {"id": "lang", "cat": "l2", "group": "locale", "nature": "risk",
     "name": "系统语言与 locale", "w": 4, "iso": "L2", "surface": "locale",
     "fn": check_lang},
    {"id": "clock", "cat": "l2", "group": "locale", "nature": "risk",
     "name": "系统时钟", "w": 6, "iso": "L3", "surface": "system",
     "fn": check_clock},

    # —— 客户端与配置（L0）——
    {"id": "env", "cat": "l3", "group": "client", "nature": "risk",
     "name": "环境变量", "w": 10, "iso": "L0", "surface": "process",
     "fn": check_env},
    {"id": "claude_cfg", "cat": "l3", "group": "client", "nature": "risk",
     "name": "客户端配置", "w": 9, "iso": "L0", "surface": "config",
     "name_key": "config", "fn": check_claude_config},
    {"id": "cfgdir", "cat": "l3", "group": "client", "nature": "risk",
     "name": "配置目录隔离", "w": 6, "iso": "L0", "surface": "config",
     "fn": check_cfgdir},
    {"id": "cli", "cat": "l3", "group": "client", "nature": "inventory",
     "name": "CLI 版本", "w": 2, "iso": "L0", "surface": "process",
     "name_key": "cli", "fn": check_cli},
    {"id": "gitid", "cat": "l3", "group": "client", "nature": "inventory",
     "name": "全局 Git 身份", "w": 2, "iso": "L2", "surface": "config",
     "fn": check_gitid},

    # —— 运行条件（不参与隔离分层）——
    {"id": "admin", "cat": "l3", "group": "run", "nature": "capability",
     "name": "运行权限", "w": 3, "iso": "", "surface": "process",
     "fn": check_admin},
    {"id": "relay", "cat": "l3", "group": "run", "nature": "inventory",
     "name": "代理客户端", "w": 2, "iso": "", "surface": "process",
     "fn": check_relay},
]

# 本机测不了、只能自评的项：不计分，但列出来，免得用户以为没查
MANUAL = [
    ("l0", "使用者实际所在地"), ("l0", "签约主体注册地"),
    ("l1", "出口 IP 类型（住宅 / 机房）"), ("l1", "近两周 IP 稳定性"),
    ("l1", "登录 / 支付 / 使用三处 IP 一致性"),
    ("l3", "是否将订阅 OAuth 令牌用于第三方工具"),
    ("l4", "支付工具类型与账单国别"), ("l4", "同卡 / 同设备绑定账号数"),
    ("l4", "是否发生过拒付"), ("l5", "额度节奏与并发会话数"),
    ("l6", "与他人的账号 / 设备关联"),
]


def run_all(state: NetState | None = None, timeout: float = 5.0,
            profile: profiles.Profile | None = None,
            region: regions.Region | None = None,
            region_source: str = "auto") -> list[dict]:
    prof = profile or profiles.load(profiles.DEFAULT_ID)
    ctx = Ctx(state=state, timeout=timeout, profile=prof,
              region=region, region_source=region_source)
    out = []
    for item in CHECKS:
        try:
            level, detail, advice = item["fn"](ctx)
        except Exception as e:
            level, detail, advice = UNKNOWN, f"检查异常：{type(e).__name__}", ""
        name = item["name"]
        if item.get("name_key"):
            name = prof.label(item["name_key"], name)
        out.append({"id": item["id"], "cat": item["cat"], "name": name,
                    "w": item["w"], "level": level, "detail": detail,
                    "advice": advice,
                    "iso": item.get("iso", ""),
                    "surface": item.get("surface", ""),
                    "group": item.get("group", ""),
                    "nature": item.get("nature", "risk")})
    return out


def group_summary(results: list[dict]) -> list[dict]:
    """按问题域汇总：每组多少项、多少待处理、多少未测。"""
    out = []
    for g in GROUPS:
        rows = [r for r in results if r.get("group") == g["id"]]
        out.append({
            **g,
            "total": len(rows),
            "todo": sum(1 for r in rows if r["level"] in (WARN, RISK)),
            "unknown": sum(1 for r in rows if r["level"] == UNKNOWN),
        })
    return out


def coverage(results: list[dict]) -> list[dict]:
    """按隔离层级统计：每层能消掉多少条结论、其中还有多少待处理。

    只统计能归到某一层的项；运行权限这类不属于隔离范畴的不计。
    """
    out = {i["id"]: {"id": i["id"], "name": i["name"], "hint": i["hint"],
                     "total": 0, "todo": 0} for i in ISO_LEVELS}
    for r in results:
        k = r.get("iso") or ""
        if k not in out:
            continue
        out[k]["total"] += 1
        if r.get("level") in (WARN, RISK):
            out[k]["todo"] += 1
    return list(out.values())


def score(results: list[dict]) -> dict:
    """加权得分 0–100。未测项不计入分母，避免「没测就当没问题」。"""
    total = got = 0.0
    n_r = n_w = n_u = 0
    for r in results:
        if r["level"] == UNKNOWN:
            n_u += 1
            continue
        total += r["w"]
        got += r["w"] * _FACTOR.get(r["level"], 0.0)
        if r["level"] == RISK:
            n_r += 1
        elif r["level"] == WARN:
            n_w += 1
    pct = round(100 * got / total) if total else 0
    name = next(n for m, n in LEVELS if pct <= m)
    return {"score": pct, "level": name, "risk": n_r, "warn": n_w,
            "unknown": n_u, "assessed_weight": int(total)}


def worst(results: list[dict]) -> str:
    lv = OK
    for r in results:
        if _RANK.get(r["level"], 0) > _RANK.get(lv, 0):
            lv = r["level"]
    return lv


def counts(results: list[dict]) -> dict:
    c = {OK: 0, WARN: 0, RISK: 0, UNKNOWN: 0}
    for r in results:
        c[r["level"]] = c.get(r["level"], 0) + 1
    return c


def priority(results: list[dict], limit: int = 6) -> list[dict]:
    """处置优先级：按 权重×等级 排序，只列命中的项。"""
    bad = [r for r in results if r["level"] in (RISK, WARN)]
    bad.sort(key=lambda r: (-(_FACTOR[r["level"]] * r["w"]), r["id"]))
    return bad[:limit]
