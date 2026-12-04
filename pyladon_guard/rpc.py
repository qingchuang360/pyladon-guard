"""stdio JSON-RPC：桌面客户端与 Python 后端之间的私有通道。

为什么不用 HTTP：
  HTTP 面板意味着后端要占一个端口、客户端要当浏览器、还要处理令牌与 CORS。
  桌面客户端不需要这些——stdin/stdout 就是最短路径，进程死了通道自然断，
  不占端口、不暴露本地服务、不需要鉴权。

协议：一行一条 JSON。
  请求  {"id":1,"route":"status","method":"GET","params":{},"body":null}
  响应  {"id":1,"ok":true,"data":{...}}  /  {"id":1,"ok":false,"error":"..."}
  事件  {"event":"tick","data":{...}}     （无 id，单向下行）
"""
from __future__ import annotations

import json
import sys
import threading
import time


def force_utf8() -> None:
    """Windows 上 Python 的 stdio 默认跟随系统代码页（GBK），而客户端按 UTF-8 读。
    不统一的话，界面上所有后端返回的中文都会变成方块——静态 HTML 却正常，
    因为那份文件本身就是 UTF-8。不能依赖启动环境是否设了 PYTHONUTF8，
    这里直接改写三个标准流。"""
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


class RpcServer:
    """把和 HTTP 面板等价的一组能力，暴露成 stdio 调用。"""

    def __init__(self, guard, out=None):
        force_utf8()
        self.guard = guard
        self.out = out or sys.stdout
        self._lock = threading.Lock()

    # ---------- 输出 ----------
    def _write(self, payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.out.write(line + "\n")
            self.out.flush()

    def reply(self, rid, data=None, error=None) -> None:
        if error is not None:
            self._write({"id": rid, "ok": False, "error": str(error)})
        else:
            self._write({"id": rid, "ok": True, "data": data})

    def event(self, name: str, data) -> None:
        self._write({"event": name, "data": data})

    # ---------- 路由 ----------
    def dispatch(self, route: str, method: str, params: dict, body):
        g = self.guard
        settings = getattr(g, "settings", None)

        if route == "status":
            return {"panel": {"build": None}, "guard": g.status()}

        if route == "settings":
            if method in ("PUT", "POST"):
                if settings is None:
                    raise RuntimeError("未加载设置")
                import copy
                draft = copy.deepcopy(settings)
                errs: list[str] = []
                rejected = draft.apply_patch(body or {}, errors=errs)
                if rejected:
                    raise RuntimeError(f"字段未通过校验：{rejected}")
                draft.save()
                info = g.reload(draft)
                return {"ok": True, **info, "settings": draft.public()}
            if settings is None:
                raise RuntimeError("未加载设置")
            return settings.public()

        if route == "logs":
            j = getattr(g, "journal", None)
            if j is None:
                raise RuntimeError("未启用日志")
            if method == "DELETE":
                j.clear()
                return {"ok": True}
            limit = int(params.get("limit") or 100)
            return {"stats": j.stats(),
                    "items": j.tail(kind=params.get("kind"),
                                    action=params.get("action"),
                                    verdict=params.get("verdict"),
                                    limit=limit)}

        if route == "stats":
            def gv(name, default):
                try:
                    return int(params.get(name) or default)
                except (TypeError, ValueError):
                    return default
            return g.stats_series(minutes=gv("minutes", 60),
                                  buckets=gv("buckets", 30))

        if route == "processes":
            return {"items": g.process_detail()}

        if route == "behavior":
            from . import behavior
            pid = str(params.get("profile") or g.profile.id)
            try:
                days = int(params.get("days") or 30)
            except (TypeError, ValueError):
                days = 30
            region_id = getattr(settings, "region", "auto") if settings else "auto"
            return behavior.report(pid, days, region_id)

        if route == "release":
            key = str((body or {}).get("key") or "")
            ok = g.release(key) if key else False
            if not ok:
                raise RuntimeError(f"解除失败：{key}")
            return {"ok": True, "key": key}

        if route == "selfcheck":
            data = dict(g.last_selfcheck or {})
            data["due_at"] = g.selfcheck_due_at()
            return data

        if route == "selfcheck/run":
            return g.run_selfcheck(notify=False)

        raise RuntimeError(f"未知路由 {route}")

    # ---------- 主循环 ----------
    def serve(self, stdin=None) -> None:
        stdin = stdin or sys.stdin
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except ValueError:
                self._write({"id": None, "ok": False, "error": "非法 JSON"})
                continue

            rid = req.get("id")
            route = str(req.get("route") or "")
            method = str(req.get("method") or "GET").upper()
            params = req.get("params") or {}
            body = req.get("body")

            try:
                data = self.dispatch(route, method, params, body)
                self.reply(rid, data)
            except Exception as e:
                self.reply(rid, error=f"{type(e).__name__}: {e}")


def run(guard) -> int:
    """阻塞运行，直到 stdin 关闭。"""
    srv = RpcServer(guard)
    srv.event("ready", {"pid": __import__("os").getpid(),
                        "at": int(time.time())})
    try:
        srv.serve()
    except KeyboardInterrupt:
        pass
    return 0
