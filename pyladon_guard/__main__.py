"""CLI 入口。只保留"命令"，不保留"配置"。

所有开关都在 %APPDATA%/pyladon/settings.json，由客户端设置页写入；
这里没有任何 --interval / --no-notify / --kill-bypass 之类的启动参数。

  python -m pyladon_guard --serve          # 启动网关 + 检测（正常用法）
  python -m pyladon_guard --selftest       # 体检
  python -m pyladon_guard --simulate       # 判定逻辑自检
  python -m pyladon_guard --status         # 查看冻结主体
  python -m pyladon_guard --release pid:1  # 解除冻结

调试用的两个环境变量（不是启动参数）：
  PYLADON_CONFIG     指定设置文件路径（测试/便携用）
  PYLADON_NO_NOTIFY  置 1 则本次不弹通知（CI/冒烟用）
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import time

from . import blocker
from . import leaks as L
from . import netmode
from .buildinfo import line as build_line
from .panel import Panel
from .guard import Guard
from .platform import current as _platform
from .settings import Settings

def _hr(ch: str = "─", n: int = 72):
    print(ch * n)


# 体检里展示的字段，必须与 Settings 真实字段一致（有测试守着）
SHOWN_SETTINGS = ("interval", "scan_interval", "enforce_conn",
                  "alert_bypass", "notify", "port")


def _load_settings() -> Settings:
    s = Settings.load(os.environ.get("PYLADON_CONFIG") or None)
    if os.environ.get("PYLADON_NO_NOTIFY"):
        s.notify = False
    return s


def cmd_selftest(_args) -> int:
    s = _load_settings()
    st = netmode.probe()
    print("Pyladon · 出口体检")
    _hr("=")
    print(f"设置文件    : {Settings.path(os.environ.get('PYLADON_CONFIG') or None)}")
    print(f"模式        : {st.mode}")
    print(f"实际出口 IP : {st.egress_ip or '探测失败'}")
    print(f"需强制      : {'是' if st.enforcing else '否（代理/TUN 未开启）'}")
    print(f"管理员      : {'是' if blocker.is_admin() else '否（只能检测，不能阻断）'}")

    _hr()
    p = st.proxy
    if p.enabled and p.host:
        print(f"系统代理    : 开启  →  {p.host}:{p.port}")
    elif p.server:
        print(f"系统代理    : 关闭（已配置 {p.server}，但开关未打开）")
    else:
        print("系统代理    : 关闭")

    _hr()
    print("网卡")
    print(f"  {'名称':<24}{'状态':<8}{'TUN':<6}IPv4")
    for a in st.adapters:
        print(f"  {a.name[:22]:<24}{'up' if a.is_up else 'down':<8}"
              f"{'是' if a.is_tun else '':<6}{', '.join(a.ips) or '-'}")
    if st.has_tun_adapter:
        print(f"  TUN 地址   : {', '.join(st.tun_ips) or '-'}")
        print(f"  TUN 接管   : {'是' if st.tun_takes_traffic else '否 ← 异常'}")

    _hr()
    print("当前设置（来自客户端设置页）")
    for k in SHOWN_SETTINGS:
        print(f"  {k:<18}{getattr(s, k)}")

    _hr()
    g = Guard(s.to_config(), settings=s)
    procs = g.process_detail(limit=8)
    print(f"有连接的进程: {len(procs)} 个（展示前 8）")
    for it in procs:
        print(f"  {it['pid']:<8}{it['name']:<22}"
              f"连接 {it['conns']:<3} 公网 {it['public_conns']}")

    _hr("=")
    if not st.enforcing:
        print("结论：代理与 TUN 均未开启，按设计不做任何阻断。")
    elif st.tun_declared_but_idle:
        print("结论：⚠ TUN 网卡存在但未接管流量 —— 当前所有连接都是直连。")
    else:
        print(f"结论：{st.mode} 生效中，出口 {st.egress_ip}。")
    return 0


def cmd_simulate(_args) -> int:
    """不依赖真实环境，用合成状态验证 classify() 的七种情形。"""
    from .netmode import (MODE_OFF, MODE_PAC, MODE_PROXY, MODE_TUN,
                          MODE_TUN_PROXY, NetState, ProxyState)

    def mk(mode, tun_takes=False, has_tun=False):
        return NetState(
            proxy=ProxyState(enabled=mode in (MODE_PROXY, MODE_PAC, MODE_TUN_PROXY),
                             server="127.0.0.1:7890", host="127.0.0.1", port=7890),
            adapters=[], tun_ips=["198.18.0.1"],
            has_tun_adapter=has_tun, tun_takes_traffic=tun_takes,
            egress_ip="198.18.0.1" if tun_takes else "203.0.113.9",
            mode=mode,
        )

    cases = [
        ("代理关闭 + 公网直连", mk(MODE_OFF), "192.168.1.9", "104.18.2.1", 443, None),
        ("系统代理 + 走本地代理", mk(MODE_PROXY), "192.168.1.9", "127.0.0.1", 7890, None),
        ("系统代理 + 公网直连", mk(MODE_PROXY), "192.168.1.9", "104.18.2.1", 443, "proxy_bypass"),
        ("TUN 生效 + 公网连接", mk(MODE_TUN, tun_takes=True, has_tun=True), "198.18.0.1", "104.18.2.1", 443, None),
        ("TUN 未接管 + 公网直连", mk(MODE_TUN_PROXY, tun_takes=False, has_tun=True), "192.168.1.9", "104.18.2.1", 443, "tun_idle"),
        ("内网直连（不算泄漏）", mk(MODE_PROXY), "192.168.1.9", "192.168.1.1", 445, None),
        ("PAC 模式（无法静态验证）", mk(MODE_PAC), "192.168.1.9", "104.18.2.1", 443, "pac_unverifiable"),
    ]

    ok = 0
    print("判定逻辑验证")
    _hr("=")
    for name, st, lip, rip, rp, expect in cases:
        got = L.classify(lip, rip, rp, st)
        passed = got == expect
        ok += passed
        print(f"  [{'PASS' if passed else 'FAIL'}] {name:<26} "
              f"expect={str(expect):<18} got={got}")
    _hr("=")
    print(f"{ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


def cmd_status(_args) -> int:
    s = _load_settings()
    g = Guard(s.to_config(), settings=s)
    st = g.status()
    net = st.get("net") or {}
    if net:
        print(f"模式 {net.get('mode')} · 出口 {net.get('egress')} · "
              f"{'强制中' if net.get('enforcing') else '未强制'}")
        _hr()
    dets = st.get("detectors") or {}
    if not dets:
        print("全部正常（无 WATCH / TRIPPED 主体）")
        return 0
    for det, items in dets.items():
        print(f"[{det}]")
        for it in items:
            until = (time.strftime("%H:%M:%S", time.localtime(it["until"]))
                     if it["until"] else "-")
            print(f"  {it['state']:<9}{it['name']:<24}"
                  f"blocks={it['blocks']:<4}until={until}  {it['reason']}")
    return 0


def cmd_release(args) -> int:
    s = _load_settings()
    g = Guard(s.to_config(), settings=s)
    hit = any(g.release(k) for k in args.release)
    print("已解除" if hit else "没有匹配的冻结主体（检查 key）")
    return 0 if hit else 1


def cmd_logs(args) -> int:
    s = _load_settings()
    g = Guard(s.to_config(), settings=s)
    n = args.logs if isinstance(args.logs, int) else 20
    items = g.journal.tail(limit=n, disk_fallback=True)
    if not items:
        print("暂无日志")
        return 0
    print(f"{'时间':<20}{'类型':<10}{'结论':<8}{'':<6}{'':<8}目标")
    _hr()
    for r in items:
        t = time.strftime("%m-%d %H:%M:%S", time.localtime(r.get("ts", 0) / 1000))
        kind = str(r.get("kind", ""))
        action = str(r.get("verdict") or r.get("action") or "")
        status = str(r.get("status", ""))
        dur = f"{r.get('duration_ms')}ms" if r.get("duration_ms") else ""
        if kind == "conn":
            target = f"{r.get('proc', '')} → {r.get('remote', '')}"
        elif kind == "process":
            target = f"{r.get('count', 0)} 个进程"
        else:
            target = str(r.get("event", ""))
        print(f"{t:<20}{kind:<10}{action:<8}{status:<6}{dur:<8}{target[:56]}")
    _hr()
    st = g.journal.stats()
    c = g.journal.counts_from_disk()
    print(f"连接 放行 {c['conn_allow']} · 警告 {c['conn_warn']} · "
          f"拦截 {c['conn_block']}")
    print(f"事件 {c['event']} · 进程快照 {c['process']} · "
          f"文件 {st['file_size']} 字节")
    return 0


def cmd_rpc(args) -> int:
    """客户端内嵌模式：不监听端口，界面走 stdio。

    监测循环跑在后台线程，RPC 主线程负责请求；
    这样界面永远能响应，而扫描不会因为一次查询被卡住。
    """
    from . import rpc as rpcmod

    s = _load_settings()
    g = Guard(s.to_config(), settings=s)
    srv = rpcmod.RpcServer(g)

    # 每轮 tick 的结果以事件推给客户端，不靠界面轮询
    orig_tick = g.tick

    def tick_and_emit():
        t = orig_tick()
        try:
            srv.event("tick", {"summary": t.summary(),
                               "conn": t.conn,
                               "findings": len(t.findings),
                               "blocked": t.blocked})
        except Exception:
            pass
        return t

    g.tick = tick_and_emit          # type: ignore[method-assign]

    th = threading.Thread(target=g.run, name="pyladon-guard", daemon=True)
    th.start()

    srv.event("ready", {"version": __import__("pyladon_guard").__version__,
                        "scope": "all"})
    try:
        srv.serve()
    except KeyboardInterrupt:
        pass
    return 0


def _panel_alive(port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/_pyladon/status", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def cmd_serve(args) -> int:
    """启动网卡级监测 + 本地面板。面板不是网关，不代理流量。"""
    s = _load_settings()
    # 允许外部（壳 / 调试）指定令牌，默认自己生成
    token = os.environ.get("PYLADON_TOKEN") or secrets.token_urlsafe(12)
    g = Guard(s.to_config(), settings=s)
    panel = Panel(g, port=s.port, control_token=token)
    port = panel.start()
    base = f"http://127.0.0.1:{port}"
    if panel.port_fallback:
        print(f"⚠ 配置端口 {s.port} 被占用，面板已改用 {port}。", flush=True)

    print(f"Pyladon Guard 已启动 · 正在保护 {g.profile.display} · 网卡级监听")
    print(f"  {build_line()}")
    _hr("=")
    print("  监测范围  : 全部进程")
    print(f"  扫描间隔  : {s.scan_interval}s")
    print(f"  三态处理  : 放行 / 警告 / 拦截"
          f"{'（拦截会断开连接）' if s.enforce_conn else '（仅记录，不断开）'}")
    print(f"  管理员    : {'是' if blocker.is_admin() else '否 —— 只能检测，不能断开'}")
    print(f"  设置文件  : {Settings.path(os.environ.get('PYLADON_CONFIG') or None)}")
    _hr()
    print("控制面板（只提供界面与接口，不代理任何流量）：")
    print(f"  {base}/_pyladon/app?t={token}")
    _hr()
    print("Pyladon 不会让你改 ANTHROPIC_BASE_URL / HTTPS_PROXY。")
    print("它站在网卡层看全部连接，浏览器、脚本、子进程同样被覆盖。")
    _hr("=")

    app_url = f"{base}/_pyladon/app?t={token}"
    if not args.once and not os.environ.get("PYLADON_NO_BROWSER"):
        try:
            import webbrowser
            webbrowser.open(app_url)
        except Exception:
            pass

    try:
        g.run(max_ticks=(1 if args.once else None))
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        panel.stop()
    print(f"面板共处理 {panel.calls} 次请求")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="pyladon-guard",
        description="请求级风险拦截。开关请在客户端设置页修改，命令行不带配置。")
    ap.add_argument("--serve", action="store_true", help="启动网关 + 检测")
    ap.add_argument("--selftest", action="store_true", help="出口体检")
    ap.add_argument("--simulate", action="store_true", help="判定逻辑自检")
    ap.add_argument("--status", action="store_true", help="查看冻结主体")
    ap.add_argument("--release", nargs="+", metavar="KEY",
                    help="解除冻结，如 pid:1234 / system:dns")
    ap.add_argument("--logs", nargs="?", const=20, type=int, metavar="N",
                    help="查看最近 N 条日志（默认 20）")
    ap.add_argument("--rpc", action="store_true",
                    help="stdio JSON-RPC 模式（桌面客户端用，不占端口）")
    ap.add_argument("--once", action="store_true", help="只跑一轮后退出（调试）")
    args = ap.parse_args(argv)

    if args.release:
        return cmd_release(args)
    if args.simulate:
        return cmd_simulate(args)
    if args.selftest:
        return cmd_selftest(args)
    if args.status:
        return cmd_status(args)
    if args.logs is not None:
        return cmd_logs(args)
    if args.rpc:
        return cmd_rpc(args)

    # 不带任何参数 = 双击启动，按正常用法处理
    return cmd_serve(args)


if __name__ == "__main__":
    sys.exit(main())
