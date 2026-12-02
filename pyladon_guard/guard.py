"""主循环：三类检测器 → 状态机 → 阻断 / 通知。

分层：
  detectors     只产出 Finding，不做决策
  statemachine  只管状态迁移与冻结时长
  guard         把两边接起来，并负责真正动手（断连接）
"""
from __future__ import annotations

import time
from datetime import datetime
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psutil

from . import blocker, leaks, netmode, profiles
from .detectors import (DnsLeakDetector, Finding, IpLeakDetector,
                        ProxyLeakDetector)
from .connwatch import ConnWatcher
from .journal import KIND_PROCESS, Journal
from .netmode import MODE_OFF, NetState
from .notify import Notifier
from .settings import RESTART_FIELDS
from .statemachine import Machine, State

_FREEZE_HINT = "可在界面点「解除阻断」——不建议在风险未排除前取消。"


def escalatable_findings(findings, enforce: bool = True):
    """哪些发现值得升级为冻结。

    两条排除：
      · warn 级不升级（常见配置，不是故障）
      · alert_only 不升级（绕过网关的流量拦不住，报出来即可）
    除非显式开了 --kill-bypass，那时才把它也纳入。
    """
    return [
        f for f in findings
        if f.severity in ("high", "critical")
        and (not f.alert_only or enforce)
    ]


@dataclass
class Config:
    profile: str = "claude"
    region: str = "auto"            # 地区基线：auto = 按本机时区推断
    monitor_enabled: bool = True   # 实时监测总开关：关掉即不采集、不判定、不断开
    scan_interval: float = 1.0     # 连接扫描节奏，独立于 interval
    enforce_conn: bool = True      # 对「拦截」结论的连接直接断开
    selfcheck_enabled: bool = True
    selfcheck_interval_h: float = 24.0
    interval: float = 3.0
    dry_run: bool = False
    notify: bool = True
    log_path: str | None = None
    state_dir: str | None = None
    log_enabled: bool = True
    log_allow: bool = True
    log_max_mb: int = 20
    # 绕过提醒：关闭后不再弹通知（检测与断开仍按 enforce_conn 执行）
    alert_bypass: bool = True


@dataclass
class Tick:
    ts: int
    mode: str
    egress: str | None
    enforcing: bool
    findings: list = field(default_factory=list)
    blocked: int = 0
    failed: int = 0
    frozen: list = field(default_factory=list)
    conn: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)

    def summary(self) -> str:
        if not self.enforcing:
            return f"[{self.mode}] 未开启代理，不干预"
        head = f"[{self.mode}] 出口 {self.egress}"
        if self.frozen:
            head += f" · 冻结 {len(self.frozen)} 个主体"
        if self.conn:
            head += (f" · 连接 放行{self.conn.get('allow',0)}"
                     f"/警告{self.conn.get('warn',0)}"
                     f"/拦截{self.conn.get('block',0)}")
        if not self.findings:
            return head + " · 无泄漏"
        if self.findings:
            head += f" · 泄漏 {len(self.findings)} 条"
        if self.blocked or self.failed:
            head += f" · 断开 {self.blocked} 失败 {self.failed}"
        return head


class Guard:
    def __init__(self, cfg: Config, settings=None):
        self.cfg = cfg
        self.settings = settings
        base = Path(cfg.state_dir) if cfg.state_dir else None
        if cfg.log_path:
            jpath: Path | None = Path(cfg.log_path)
        elif base:
            jpath = base.parent / "logs" / "journal.jsonl"
        else:
            jpath = None
        self.profile = profiles.load(cfg.profile)
        self.region, self.region_source = None, "auto"
        self._resolve_region()
        self.journal = Journal(jpath, enabled=cfg.log_enabled,
                               max_bytes=cfg.log_max_mb * 1024 * 1024)
        self.notifier = Notifier(enabled=cfg.notify, journal=self.journal)
        self.watcher = ConnWatcher(self.journal)
        self._last_scan = 0.0
        self._proc_sig: tuple | None = None   # None = 还没写过，首轮必写
        self.last_net = None                   # 最近一次探针结果，供控制面读取
        self.last_selfcheck: dict = {"at": 0, "results": [], "worst": "unknown"}
        self._selfcheck_seen: dict = {}
        self._series_cache: tuple[float, dict] | None = None
        self.limiter = blocker.RateLimiter(window=15.0)
        self._last_mode: str | None = None
        self._admin_warned = False
        self._last_run: dict[str, float] = {}

        self.detectors = [ProxyLeakDetector(), DnsLeakDetector(), IpLeakDetector()]
        self._labels = {d.name: d.label for d in self.detectors}
        self.machines: dict[str, Machine] = {}
        for d in self.detectors:
            self.machines[d.name] = Machine(
                path=(base / f"state_{d.name}.json") if base else None,
                window=d.window, threshold=d.threshold,
            )

    # ---------- 通知 ----------
    def _announce_mode(self, state: NetState) -> None:
        prev, cur = self._last_mode, state.mode
        if prev == cur:
            return
        self._last_mode = cur
        if cur != MODE_OFF and prev in (None, MODE_OFF):
            self.notifier.toast(
                "已开始强制走代理",
                f"当前模式 {cur}，出口 {state.egress_ip or '未知'}。绕过代理的连接将被阻断。",
                key="mode_on", cooldown=5)
            self.notifier.event("mode_on", {"mode": cur, "egress": state.egress_ip})
        elif cur == MODE_OFF and prev not in (None, MODE_OFF):
            self.notifier.toast("代理已关闭", "已停止强制。", key="mode_off", cooldown=5)
            self.notifier.event("mode_off", {})

    def _warn_admin(self) -> None:
        if self._admin_warned or blocker.is_admin():
            return
        self._admin_warned = True
        self.notifier.toast(
            "需要管理员权限",
            "检测到泄漏但无法阻断。请以管理员身份重新运行。",
            key="admin", cooldown=300)

    def _notify_trip(self, det_label: str, subj) -> None:
        remain = max(0, int(subj.tripped_until - time.time()))
        hh, mm = remain // 3600, (remain % 3600) // 60
        self.notifier.toast(
            f"已冻结：{subj.name}",
            f"{det_label} 连续触发，已阻断至今晚 23:59:59（剩余 {hh}h{mm}m）。"
            f"{_FREEZE_HINT}",
            key=f"trip:{subj.key}", cooldown=10)
        self.notifier.event("trip", {
            "detector": det_label, "subject": subj.key, "name": subj.name,
            "until": int(subj.tripped_until), "reason": subj.reason,
            "remaining_sec": remain,
        })

    # ---------- 阻断动作 ----------
    def _kill(self, pid: int, local: str, remote: str, *, force: bool = False) -> bool:
        """只删这一条 TCP 连接，绝不动进程。
        force=True 用于已冻结主体：跳过限流，否则客户端重试会被放过。"""
        if self.cfg.dry_run:
            return False
        if not blocker.is_admin():
            self._warn_admin()
            return False
        if not force and not self.limiter.allow(f"{pid}:{remote}"):
            return False
        ok, msg = blocker.kill_connection(local, remote)
        if not ok:
            self.notifier.event("block_fail",
                                {"pid": pid, "remote": remote, "error": msg})
        return ok

    def _freeze_subject(self, subj) -> tuple[int, int]:
        """冻结一个主体：pid 主体只清自己，system 主体清全部公网连接。"""
        ok = fail = 0
        pid = (int(subj.key.split(":", 1)[1])
               if subj.key.startswith("pid:") else None)
        for cpid, local, remote in leaks.public_connections(pid):
                if self.cfg.dry_run:
                    continue
                if self._kill(cpid, local, remote, force=True):
                    ok += 1
                else:
                    fail += 1
        return ok, fail

    # ---------- 一次采样 ----------
    def tick(self) -> Tick:
        state = netmode.probe()
        self.last_net = state
        self._announce_mode(state)
        t = Tick(ts=int(time.time()), mode=state.mode,
                 egress=state.egress_ip, enforcing=state.enforcing)

        # 总开关关掉：一次探测都不做，直接返回。
        # 界面据此显示"已暂停"，而不是把旧数字当成实时值。
        if not self.cfg.monitor_enabled:
            t.enforcing = False
            t.notes.append("paused")
            return t

        if not state.enforcing:
            return t

        if state.tun_declared_but_idle:
            self.notifier.toast(
                "TUN 未接管流量",
                f"检测到 TUN 网卡，但实际出口是 {state.egress_ip or '未知'}。"
                "当前所有连接都未经代理。",
                key="tun_idle", cooldown=120)
            self.notifier.event("tun_idle", {"egress": state.egress_ip})
            t.notes.append("tun_idle")

        self._log_processes()
        now = time.monotonic()

        # 1) 跑检测器（各自限频）
        all_findings: list[Finding] = []
        for det in self.detectors:
            if det.name == "proxy" and not self.cfg.alert_bypass:
                continue        # 用户关掉了"绕过网关"提醒
            if now - self._last_run.get(det.name, 0) < det.interval:
                continue
            self._last_run[det.name] = now
            try:
                fs = det.run(state)
            except Exception as e:
                t.notes.append(f"{det.name}:error:{e}")
                continue
            all_findings.extend(fs)

            if self.cfg.dry_run:
                continue

            # 2) 状态迁移。
            # 只有 high/critical 才计入升级：warn 多是"存在回退风险"这类常见配置，
            # 拿它去冻结进程会把正常环境误判成故障。
            m = self.machines[det.name]
            escalatable = escalatable_findings(fs, self.cfg.enforce_conn)
            seen = {f.subject_key for f in escalatable}
            for f in escalatable:
                tr = m.on_leak(f.subject_key, f.subject_name, f.title)
                if tr.just_tripped:
                    self._notify_trip(det.label, tr.subject)
            for key in list(m.subjects):
                if key not in seen:
                    tr = m.on_clean(key)
                    if tr.just_released:
                        self.notifier.toast(
                            "已恢复正常", f"{tr.subject.name} 解除监控状态。",
                            key=f"rel:{key}", cooldown=30)

        # 2b) 网卡级：全部进程的全部连接，三态结论
        if now - self._last_scan >= self.cfg.scan_interval:
            self._last_scan = now
            try:
                recs = self.watcher.scan(state)
            except Exception as e:
                recs = []
                t.notes.append(f"conn:error:{e}")
            if recs:
                counts = self.watcher.write(recs)
                t.conn = counts
                t.notes.append(f"conn:{counts['allow']}/{counts['warn']}"
                               f"/{counts['block']}")
                if self.cfg.enforce_conn and not self.cfg.dry_run:
                    for r in recs:
                        if r.verdict != "block" or not r.pid:
                            continue
                        if self._kill(r.pid, r.local, r.remote, force=True):
                            t.blocked += 1

        # 2c) 环境自检：按间隔跑，默认 24 小时
        if self.cfg.selfcheck_enabled:
            due = (not self.last_selfcheck["at"]
                   or time.time() - self.last_selfcheck["at"]
                   >= self.cfg.selfcheck_interval_h * 3600)
            if due:
                self.run_selfcheck()

        t.findings = all_findings

        if self.cfg.dry_run:
            for f in all_findings:
                t.notes.append(f"dry:{f.kind}:{f.detail}")
            return t

        # 3) 冻结主体清单（阻断本身发生在网关的请求路径上）
        frozen_keys: set[str] = set()
        for det in self.detectors:
            m = self.machines[det.name]
            for subj in m.tripped():
                frozen_keys.add(subj.key)
                t.frozen.append({"detector": det.name, "subject": subj.key,
                                 "name": subj.name,
                                 "until": int(subj.tripped_until)})

        # 3b) 强制执行：冻结主体清空全部外联 + 单条泄漏连接断开
        if self.cfg.enforce_conn:
            for det in self.detectors:
                for subj in self.machines[det.name].tripped():
                    ok, fail = self._freeze_subject(subj)
                    t.blocked += ok
                    t.failed += fail
            for f in all_findings:
                if f.subject_key in frozen_keys or f.pid is None:
                    continue
                if self._kill(f.pid, f.evidence.get("local", ""),
                              f.evidence.get("remote", "")):
                    t.blocked += 1
                else:
                    t.failed += 1

        if all_findings:
            self.notifier.event("findings", {
                "count": len(all_findings),
                "blocked": t.blocked, "failed": t.failed,
                "frozen": len(t.frozen),
                "items": [f.as_dict() for f in all_findings[:15]],
            })
            sample = all_findings[0]
            # 标题必须如实反映"到底断没断"，不能一律说已阻断
            if t.blocked:
                title = f"已阻断 {t.blocked} 项"
                tail = "已断开对应连接。"
            elif all(f.alert_only for f in all_findings):
                title = f"检测到 {len(all_findings)} 条绕过代理的连接"
                tail = "这些连接无法在此拦截，请检查代理设置。"
            else:
                title = f"检测到 {len(all_findings)} 项异常"
                tail = ("未能断开（可能缺少管理员权限，或当前为记录模式）。")
            self.notifier.toast(title, f"{sample.title}：{sample.detail}。{tail}",
                                key="leak", cooldown=30)
        return t

    # ---------- 趋势 ----------
    def stats_series(self, minutes: int = 60, buckets: int = 30) -> dict:
        now = time.monotonic()
        if self._series_cache and now - self._series_cache[0] < 8.0:
            cached = self._series_cache[1]
            if cached.get("window") == minutes and cached.get("buckets") == buckets:
                return cached
        data = self.journal.series(minutes=minutes, buckets=buckets)
        data["paused"] = not self.cfg.monitor_enabled
        self._series_cache = (now, data)
        return data

    # ---------- 环境自检 ----------
    def run_selfcheck(self, notify: bool = True) -> dict:
        """跑一遍环境检查并记录。秒级阻塞，只每 24 小时一次。"""
        from . import checks as C
        from . import netmode
        state = self.last_net or netmode.probe()   # 手动触发时也要有状态
        if self.last_net is None:
            self.last_net = state
        results = C.run_all(state, profile=self.profile,
                            region=self.region,
                            region_source=self.region_source)
        worst = C.worst(results)
        sc = C.score(results)
        res = {"at": int(time.time()), "results": results,
               "worst": worst, "counts": C.counts(results),
               "score": sc["score"], "level": sc["level"],
               "priority": C.priority(results),
               "coverage": C.coverage(results),
               "groups": C.group_summary(results),
               "region": {"id": self.region.id, "name": self.region.name,
                          "short": self.region.short,
                          "source": self.region_source,
                          "utc": list(self.region.utc),
                          "tip": self.region.tip},
               "manual": [{"cat": c, "name": n} for c, n in C.MANUAL]}
        self.last_selfcheck = res

        # 与上次比对：新出现的风险才提醒，避免每天重复同一条
        seen = self._selfcheck_seen
        fresh = [r for r in results
                 if r["level"] in (C.RISK, C.WARN)
                 and seen.get(r["id"]) != r["level"]]
        self._selfcheck_seen = {r["id"]: r["level"] for r in results}

        self.journal.write({"kind": "event", "event": "selfcheck",
                            "worst": worst, "counts": res["counts"],
                            "fresh": [r["id"] for r in fresh]})

        if notify and fresh and worst != "ok":
            head = "；".join(f"{r['name']}" for r in fresh[:3])
            self.notifier.toast(
                f"环境自检发现 {len(fresh)} 项需要处理",
                f"{head}。打开面板查看建议。",
                key="selfcheck:" + ",".join(sorted(r["id"] for r in fresh)),
                cooldown=6 * 3600)
            self.notifier.event("selfcheck_findings",
                                {"ids": [r["id"] for r in fresh]})
        return res

    def selfcheck_due_at(self) -> int:
        if not self.cfg.selfcheck_enabled:
            return 0
        at = self.last_selfcheck.get("at") or int(time.time())
        return int(at + self.cfg.selfcheck_interval_h * 3600)

    # ---------- 进程明细 ----------
    def process_detail(self, limit: int = 100) -> list[dict]:
        """所有有网络连接的进程：路径、命令行、连接数、当前状态。

        不按关键字筛选——检测范围就是全部进程；按公网连接数排序，
        让真正在对外通信的排在前面。
        """
        by_pid: dict[int, list] = {}
        for kind in ("tcp", "udp"):
            try:
                for c in psutil.net_connections(kind=kind):
                    if c.pid:
                        by_pid.setdefault(c.pid, []).append(c)
            except (psutil.AccessDenied, OSError):
                continue

        out: list[dict] = []
        for pid, conns in by_pid.items():
            info = {"name": "", "exe": "", "cmdline": "", "created": 0}
            try:
                p = psutil.Process(pid)
                info["name"] = p.name()
                info["exe"] = p.exe() or ""
                info["cmdline"] = " ".join(p.cmdline())[:300]
                info["created"] = int(p.create_time())
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

            public = sum(1 for c in conns
                         if c.raddr and leaks.is_public(c.raddr[0]))
            state = "NORMAL"
            for mach in self.machines.values():
                subj = mach.subjects.get(f"pid:{pid}")
                if subj and subj.state != State.NORMAL:
                    state = subj.state.value
            out.append({
                "pid": pid, "name": info["name"], "exe": info["exe"],
                "cmdline": info["cmdline"], "created": info["created"],
                "conns": len(conns), "public_conns": public, "state": state,
            })

        out.sort(key=lambda x: (-x["public_conns"], -x["conns"], x["pid"]))
        return out[:limit]

    def _log_processes(self) -> None:
        """进程集合变化时才落一条，避免日志被快照刷满。"""
        watched = {i["pid"]: i["name"] for i in self.process_detail(limit=200)}
        sig = tuple(sorted(watched.items()))
        if sig == self._proc_sig:
            return
        self._proc_sig = sig
        self.journal.write({"kind": KIND_PROCESS,
                            "count": len(watched),
                            "items": self.process_detail()})

    # ---------- 设置热更新（客户端设置页调用） ----------
    def reload(self, settings) -> dict:
        """不重启就生效的字段立即生效；端口/上游/数据目录需要重启。"""
        prev = asdict(self.settings) if self.settings else {}
        self.settings = settings
        self.cfg = settings.to_config()
        self.profile = profiles.load(self.cfg.profile)
        self._resolve_region()
        self.notifier.enabled = self.cfg.notify
        self.journal.enabled = self.cfg.log_enabled
        self.journal.max_bytes = self.cfg.log_max_mb * 1024 * 1024
        cur = asdict(settings)
        changed = [k for k, v in cur.items() if prev.get(k) != v]
        # 基准变了，旧结论作废：让界面重新跑一次，而不是拿旧地区的结果充数
        if any(k in changed for k in ("region", "profile")):
            self.last_selfcheck = {"at": 0, "results": [], "worst": "unknown"}
            self._selfcheck_seen = {}
        return {
            "changed": changed,
            "restart_required": [k for k in changed if k in RESTART_FIELDS],
        }

    def _resolve_region(self) -> None:
        """声明地区优先，未指定就按本机时区推断（来源要如实标出）。"""
        from . import regions as _regions
        off = datetime.now().astimezone().utcoffset()
        offh = (off.total_seconds() / 3600.0) if off else 0.0
        tzname = time.tzname[0] if time.tzname else ""
        self.region, self.region_source = _regions.resolve(
            self.cfg.region, offh, tzname)

    # ---------- 状态查询 / 解除 ----------
    def status(self) -> dict:
        net = {}
        if self.last_net is not None:
            n = self.last_net
            net = {"mode": n.mode, "egress": n.egress_ip,
                   "enforcing": n.enforcing,
                   "tun_declared_but_idle": n.tun_declared_but_idle,
                   "proxy_enabled": n.proxy.enabled,
                   "proxy_server": n.proxy.server or ""}
        out = {}
        for name, m in self.machines.items():
            items = []
            for s in m.subjects.values():
                if s.state == State.NORMAL:
                    continue
                items.append({
                    "key": s.key, "name": s.name, "state": s.state.value,
                    "blocks": s.blocks, "reason": s.reason,
                    "until": int(s.tripped_until),
                    "remaining": m.remaining(s) if s.state == State.TRIPPED else 0,
                })
            if items:
                out[name] = items
        prof = {"id": self.profile.id, "display": self.profile.display,
                "short": self.profile.short, "tagline": self.profile.tagline,
                "vendor": self.profile.vendor}
        scope = {"profile": prof,
                 "region": {"id": self.region.id, "name": self.region.name,
                            "short": self.region.short,
                            "source": self.region_source,
                            "utc": list(self.region.utc)},
                 "scope": "all",
                 "monitor_enabled": self.cfg.monitor_enabled,
                 "selfcheck_enabled": self.cfg.selfcheck_enabled,
                 "selfcheck_interval_h": self.cfg.selfcheck_interval_h,
                 "scan_interval": self.cfg.scan_interval,
                 "enforce_conn": self.cfg.enforce_conn}
        from .buildinfo import info as build_info
        return {"net": net, "detectors": out, "scope": scope,
                "build": build_info()}

    def release(self, key: str) -> bool:
        hit = False
        for m in self.machines.values():
            if m.release(key):
                hit = True
        if hit:
            self.notifier.event("release", {"subject": key})
            self.notifier.toast("已解除阻断", f"{key} 已恢复。{_FREEZE_HINT}",
                                key=f"rel:{key}", cooldown=1)
        return hit

    def _any_frozen(self) -> bool:
        return any(m.tripped() for m in self.machines.values())

    def run(self, max_ticks: int | None = None, quiet: bool = False) -> None:
        n = 0
        while max_ticks is None or n < max_ticks:
            n += 1
            try:
                t = self.tick()
                if not quiet:
                    print(t.summary(), flush=True)
                    for note in t.notes[:3]:
                        print("   ·", note, flush=True)
            except Exception as e:
                if not quiet:
                    print(f"[guard] tick error: {e}", flush=True)
            if max_ticks is None or n < max_ticks:
                time.sleep(self.cfg.interval)
