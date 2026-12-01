"""产品档案：同一套网卡级内核，服务多款产品。

内核（采集 / 判定 / 执行）与产品无关；差异全部收敛到这里声明的几项：
  · 名字与文案
  · 客户端配置目录与文件名
  · 官方端点（用于判断是否被改到第三方）
  · 环境变量键、CLI 命令、进程关键字、hosts 关键字

新增一款产品 = 加一个 JSON，不改代码。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DIR = Path(__file__).resolve().parent / "profiles"
DEFAULT_ID = "claude"


@dataclass(frozen=True)
class Profile:
    id: str
    display: str
    short: str
    vendor: str
    tagline: str
    cli: str
    config_dir: str
    config_files: tuple[str, ...]
    config_env: str
    env_keys: tuple[str, ...]
    official_hosts: tuple[str, ...]
    hosts_patterns: tuple[str, ...]
    process_needles: tuple[str, ...]
    labels: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)

    def label(self, key: str, fallback: str = "") -> str:
        return str(self.labels.get(key) or fallback)

    @property
    def config_path(self) -> Path:
        return Path(self.config_dir).expanduser()


def _tuple(v) -> tuple[str, ...]:
    if isinstance(v, str):
        return (v,)
    return tuple(str(x) for x in (v or ()))


def load(profile_id: str = DEFAULT_ID) -> Profile:
    """读档案；文件缺失或损坏时退回内置 Claude 档案，保证永远能启动。"""
    pid = (profile_id or DEFAULT_ID).strip().lower()
    path = DIR / f"{pid}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}

    if not raw:
        raw = {
            "id": DEFAULT_ID, "display": "Pyladon For Claude",
            "short": "Claude", "vendor": "Anthropic",
            "tagline": "本地流量守卫 · 数据不出本机",
            "cli": "claude", "config_dir": "~/.claude",
            "config_files": ["settings.json"],
            "env_keys": ["ANTHROPIC_BASE_URL"],
            "official_hosts": ["api.anthropic.com", "anthropic.com"],
            "hosts_patterns": ["anthropic", "claude"],
            "process_needles": ["claude", "anthropic"],
            "labels": {"config": "Claude 配置", "cli": "CLI 版本",
                       "env": "环境变量"},
            "usage": {"format": "claude",
                      "sources": ["./projects/**/*.jsonl"]},
        }

    return Profile(
        id=str(raw.get("id") or pid),
        display=str(raw.get("display") or f"Pyladon For {pid.title()}"),
        short=str(raw.get("short") or pid.title()),
        vendor=str(raw.get("vendor") or ""),
        tagline=str(raw.get("tagline") or "本地流量守卫"),
        cli=str(raw.get("cli") or pid),
        config_dir=str(raw.get("config_dir") or f"~/.{pid}"),
        config_files=_tuple(raw.get("config_files")),
        config_env=str(raw.get("config_env") or ""),
        env_keys=_tuple(raw.get("env_keys")),
        official_hosts=_tuple(raw.get("official_hosts")),
        hosts_patterns=_tuple(raw.get("hosts_patterns")),
        process_needles=_tuple(raw.get("process_needles")),
        labels=dict(raw.get("labels") or {}),
        usage=dict(raw.get("usage") or {}),
    )


def available() -> list[str]:
    return sorted(p.stem for p in DIR.glob("*.json"))
