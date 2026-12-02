"""设置：唯一事实来源是 %APPDATA%/pyladon/settings.json。

启动参数里不再有任何业务开关——那些都归客户端设置页。
命令行只保留"命令"（selftest / simulate / serve / status），不保留"配置"。

写入是原子的（临时文件 + os.replace），并做边界钳制：
客户端传什么都不能把采样间隔配成 0 秒或把端口配成 70000。
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

FILE_NAME = "settings.json"

# 只在重启后生效的字段
RESTART_FIELDS = {"port", "state_dir"}

# (最小值, 最大值)；超出即钳制，并在响应里告知
BOUNDS: dict[str, tuple[float, float]] = {
    "interval": (1.0, 60.0),
    "port": (0, 65535),
    "log_max_mb": (1, 500),
    "scan_interval": (0.5, 10.0),
    "selfcheck_interval_h": (1, 168),
}


def _sanitize_dir(value: str, settings_path: Path) -> str:
    """state_dir 必须能长期存活。

    把临时目录写进配置是最常见的坑：测试跑过一次，配置就指向了一个
    早已被删除的 temp 路径，用户下次启动直接崩。这里统一纠回默认位置。
    """
    fallback = str(settings_path.parent / "guard")
    if not value:
        return fallback
    try:
        target = Path(value).expanduser()
    except (OSError, ValueError):
        return fallback
    try:
        tmp_root = Path(tempfile.gettempdir()).resolve()
        if target.resolve().is_relative_to(tmp_root):
            return fallback
    except (OSError, ValueError):
        return fallback
    return str(target)


def default_dir() -> Path:
    """数据目录由平台层决定：Windows=%APPDATA%，macOS=~/Library/Application Support。"""
    from .platform import current
    return current().app_dir()


@dataclass
class Settings:
    # —— 产品档案：决定文案、配置目录、官方端点与关键字 ——
    profile: str = "claude"

    # —— 地区基线：声明「这个账号在哪个国家」——
    # auto = 按本机时区推断；指定值则用该地区作息与语言基线比对环境
    region: str = "auto"

    # —— 总开关：关掉后不做任何采集与判定 ——
    monitor_enabled: bool = True

    # —— 采样 ——
    interval: float = 3.0              # 资源类检测的间隔（秒）
    scan_interval: float = 1.0         # 网卡级连接扫描间隔，独立于 interval

    # —— 面板（只提供界面与接口，不代理流量）——
    port: int = 9939                   # 面板端口；被占用时自动回退随机

    # —— 阻断策略 ——
    alert_bypass: bool = True          # 绕过代理的连接是否提醒
    enforce_conn: bool = True          # 对「拦截」结论的连接直接断开
    # —— 环境自检 ——
    selfcheck_enabled: bool = True     # 24 小时自动体检并预警
    selfcheck_interval_h: float = 24.0

    # —— 通知与日志 ——
    notify: bool = True
    log_enabled: bool = True           # 是否写日志
    log_allow: bool = True             # 是否记录"放行"（量大，可关）
    log_max_mb: int = 20               # 单文件上限，超出轮转，保留 3 份
    log_path: str = ""                 # 空 = 默认 <app_dir>/logs/journal.jsonl
    state_dir: str = ""

    # ---------- 取值 ----------
    @classmethod
    def path(cls, override: str | os.PathLike | None = None) -> Path:
        if override:
            return Path(override)
        return default_dir() / FILE_NAME

    @classmethod
    def load(cls, override: str | os.PathLike | None = None) -> "Settings":
        p = cls.path(override)
        if not p.exists():
            s = cls()
            s._source = p          # 记住自己的位置，别写回默认目录
            s.state_dir = str(p.parent / "guard")
            s.save(p)
            return s
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        s = cls()
        s._source = p
        errs: list[str] = []
        s.apply_patch(raw, errors=errs)   # 逐字段校验，坏值回落默认
        s.state_dir = _sanitize_dir(s.state_dir, p)
        return s

    def save(self, override: str | os.PathLike | None = None) -> None:
        p = (Path(override) if override
             else getattr(self, "_source", None) or self.path())
        p.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(asdict(self), ensure_ascii=False, indent=2)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # ---------- 校验 ----------
    def apply_patch(self, patch: dict[str, Any],
                    errors: list[str] | None = None) -> list[str]:
        """把 patch 合并进来。返回被拒绝的字段名列表。"""
        errs = errors if errors is not None else []
        rejected: list[str] = []

        for k, v in patch.items():
            if k not in self.__dataclass_fields__:
                errs.append(f"未知字段 {k}")
                rejected.append(k)
                continue
            try:
                setattr(self, k, self._coerce(k, v))
            except (TypeError, ValueError) as e:
                errs.append(f"{k}: {e}")
                rejected.append(k)
        return rejected

    @staticmethod
    def _coerce(k: str, v: Any) -> Any:
        if k in ("interval", "scan_interval", "selfcheck_interval_h"):
            f = float(v)
            lo, hi = BOUNDS[k]
            return max(lo, min(hi, f))
        if k in ("port", "log_max_mb"):
            i = int(v)
            lo, hi = BOUNDS[k]
            return max(lo, min(hi, i))
        if k == "region":
            from . import regions
            v = str(v).strip().lower() or "auto"
            if v != regions.AUTO and regions.get(v) is None:
                raise ValueError(f"未知地区：{v}")
            return v
        if k == "profile":
            from . import profiles
            v = str(v).strip().lower()
            if v not in profiles.available():
                raise ValueError(f"未知产品档案：{v}")
            return v
        if k in ("alert_bypass", "notify", "selfcheck_enabled",
                 "log_enabled", "log_allow", "enforce_conn",
                 "monitor_enabled"):
            if isinstance(v, str):
                return v.strip().lower() in ("1", "true", "yes", "on")
            return bool(v)
        if k == "needles":
            if isinstance(v, str):
                v = [v]
            items = [str(x).strip() for x in v if str(x).strip()]
            if not items:
                raise ValueError("至少保留一个关键字")
            if len(items) > 8:
                raise ValueError("最多 8 个关键字")
            return items
        return str(v)

    # ---------- 视图 ----------
    def public(self) -> dict:
        """给客户端看的一份，不含任何敏感项。"""
        d = asdict(self)
        d["settings_path"] = str(getattr(self, "_source", None) or self.path())
        d["bounds"] = {k: list(v) for k, v in BOUNDS.items()}
        d["restart_fields"] = sorted(RESTART_FIELDS)
        from . import regions
        d["region_options"] = regions.options()
        return d

    def to_config(self):
        """转成 guard 用的运行时快照。"""
        from .guard import Config
        return Config(
            profile=self.profile,
            region=self.region,
            monitor_enabled=self.monitor_enabled,
            interval=self.interval,
            scan_interval=self.scan_interval,
            enforce_conn=self.enforce_conn,
            selfcheck_enabled=self.selfcheck_enabled,
            selfcheck_interval_h=self.selfcheck_interval_h,
            notify=self.notify,
            log_path=self.log_path or None,
            state_dir=self.state_dir or None,
            alert_bypass=self.alert_bypass,
            log_enabled=self.log_enabled,
            log_allow=self.log_allow,
            log_max_mb=self.log_max_mb,
        )
