"""本地面板：界面与控制面的 HTTP 服务。

**它不是网关，不代理任何流量。**

这个区分是产品成立的前提：流量监控发生在网卡层（见 connwatch.py），
看的是本机所有进程的全部 TCP/UDP 连接。本模块只负责把数据交给界面看，
以及接受设置修改。任何试图把它当代理用的请求都会被明确拒绝。

历史上这里曾经是"转发网关"（Claude Code → 本端口 → 上游），
那条路只覆盖 API 请求，会漏掉浏览器与脚本的流量，已废弃。
"""
from __future__ import annotations

import copy
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONTROL_PREFIX = "/_pyladon/"

# 非控制面路径的回应，把"这里不是代理"说清楚
_NOT_A_PROXY = {
    "type": "error",
    "error": {
        "type": "pyladon_not_a_proxy",
        "message": ("Pyladon 是网卡级监听，这个端口只提供控制面板，不代理流量。"
                    "请取消对 ANTHROPIC_BASE_URL / HTTPS_PROXY 的指向。"),
    },
}


class _Server(ThreadingHTTPServer):
    """Windows 上 HTTPServer 默认 allow_reuse_address=1，会让两个进程
    同时绑上同一个端口，请求随机落到其中一个——表现为"界面数据不对/401"。
    这里关掉复用，端口被占就老老实实报错。"""
    allow_reuse_address = False
    daemon_threads = True


class _Handler(BaseHTTPRequestHandler):
    panel: "Panel" = None
    protocol_version = "HTTP/1.1"
    server_version = "PyladonPanel/0.5"

    def log_message(self, fmt, *args):
        pass

    def address_string(self):
        return self.client_address[0]

    # ---------- 输出 ----------
    def _send_json(self, status: int, payload: dict,
                   extra: dict | None = None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _send_html(self, status: int, text: str):
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def _send_css(self, status: int, text: str):
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/css; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def _read_body(self) -> bytes:
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            chunks = []
            while True:
                line = self.rfile.readline().strip()
                if not line:
                    break
                try:
                    size = int(line, 16)
                except ValueError:
                    break
                if size == 0:
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            return b"".join(chunks)
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    # ---------- 入口 ----------
    def _dispatch(self):
        if self.path in ("/favicon.ico", "/robots.txt"):
            self.send_response(204)
            self.end_headers()
            return

        if not self.path.startswith(CONTROL_PREFIX):
            # 拒绝一切转发请求，并把原因写明白
            self.panel.calls += 1
            self._send_json(404, _NOT_A_PROXY)
            return

        self._control()

    do_GET = do_POST = do_PUT = do_DELETE = _dispatch

    def do_CONNECT(self):
        """明确拒绝：本端口不是代理，不做 CONNECT 隧道。"""
        self.send_response(405, "Not a Proxy")
        body = json.dumps(_NOT_A_PROXY).encode("utf-8")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    # ---------- 控制面 ----------
    def _control(self):
        panel = self.panel
        guard = panel.guard
        body = self._read_body()
        panel.calls += 1

        raw = self.path[len(CONTROL_PREFIX):]
        route, _, query = raw.partition("?")
        route = route.strip("/")
        qs = urllib.parse.parse_qs(query)

        if self.command in ("PUT", "POST", "DELETE") and panel.control_token:
            if self.headers.get("x-pyladon-token") != panel.control_token:
                self._send_json(401, {"error": "写入需要 x-pyladon-token"})
                return

        try:
            payload = json.loads(body) if body else {}
        except ValueError:
            self._send_json(400, {"error": "请求体不是合法 JSON"})
            return

        settings = getattr(guard, "settings", None)

        if route.startswith("octop-theme/") and self.command == "GET":
            name = route.split("/", 1)[1]
            css = panel.static_css(name)
            if css is None:
                self._send_json(404, {"error": "no such stylesheet"})
                return
            self._send_css(200, css)
            return

        if route == "app" and self.command == "GET":
            tok = (qs.get("t") or [""])[0]
            if panel.control_token and tok != panel.control_token:
                self._send_html(401,
                                "<meta charset=utf-8><h1>401</h1>"
                                "<p>需要带 t=令牌 打开本页面。</p>")
                return
            html = panel.app_html()
            if html is None:
                self._send_html(404, "<meta charset=utf-8><h1>404</h1>"
                                     "<p>找不到 webui/index.html</p>")
                return
            self._send_html(200, html)
            return

        if route == "settings" and self.command == "GET":
            if settings is None:
                self._send_json(503, {"error": "未加载设置"})
                return
            self._send_json(200, settings.public())
            return

        if route == "settings" and self.command in ("PUT", "POST"):
            if settings is None:
                self._send_json(503, {"error": "未加载设置"})
                return
            draft = copy.deepcopy(settings)
            errs: list[str] = []
            rejected = draft.apply_patch(payload, errors=errs)
            if rejected:
                self._send_json(400, {
                    "error": "有字段未通过校验，本次修改未生效",
                    "rejected": rejected, "details": errs,
                    "settings": settings.public(),
                })
                return
            try:
                draft.save()
            except OSError as e:
                self._send_json(500, {"error": f"写入失败：{e}"})
                return
            info = guard.reload(draft)
            self._send_json(200, {"ok": True, **info,
                                  "settings": draft.public()})
            return

        if route == "stats" and self.command == "GET":
            def qint(name: str, default: int, lo: int, hi: int) -> int:
                try:
                    v = int((qs.get(name) or [default])[0])
                except (TypeError, ValueError):
                    v = default
                return max(lo, min(hi, v))
            self._send_json(200, guard.stats_series(
                minutes=qint("minutes", 60, 1, 1440),
                buckets=qint("buckets", 30, 4, 120)))
            return

        if route == "logs" and self.command == "GET":
            j = panel.journal
            if j is None:
                self._send_json(503, {"error": "未启用日志"})
                return

            def q1(name):
                v = qs.get(name)
                return v[0] if v else None

            try:
                limit = int(q1("limit") or 100)
            except (TypeError, ValueError):
                limit = 100
            since = q1("since")
            items = j.tail(
                kind=q1("kind"), action=q1("action"), verdict=q1("verdict"),
                limit=limit,
                since_ms=int(since) if since and since.isdigit() else None)
            self._send_json(200, {"stats": j.stats(), "items": items})
            return

        if route == "logs" and self.command == "DELETE":
            if panel.journal is not None:
                panel.journal.clear()
            self._send_json(200, {"ok": True})
            return

        if route == "processes" and self.command == "GET":
            self._send_json(200, {"items": guard.process_detail()})
            return

        if route == "behavior" and self.command == "GET":
            from . import behavior
            pid = (qs.get("profile") or [""])[0].strip() or guard.profile.id
            try:
                days = int((qs.get("days") or ["30"])[0])
            except (TypeError, ValueError):
                days = 30
            region_id = getattr(settings, "region", "auto") if settings else "auto"
            try:
                payload = behavior.report(pid, days, region_id)
            except Exception as e:      # 单端数据损坏不应拖垮整页
                payload = {"available": False, "totals": {}, "hourly": [],
                           "daily": [], "rhythm": {"peak": {}, "flags": []},
                           "hint": f"读取失败：{type(e).__name__}: {e}",
                           "profile": {"id": pid, "display": pid}}
            self._send_json(200, payload)
            return

        if route == "status" and self.command == "GET":
            self._send_json(200, {"panel": panel.stats(),
                                  "guard": guard.status()})
            return

        if route == "selfcheck" and self.command == "GET":
            data = dict(guard.last_selfcheck or {})
            data["due_at"] = guard.selfcheck_due_at()
            self._send_json(200, data)
            return

        if route == "selfcheck/run" and self.command == "POST":
            self._send_json(200, guard.run_selfcheck(notify=False))
            return

        if route == "release" and self.command == "POST":
            key = str(payload.get("key") or "")
            ok = guard.release(key) if key else False
            self._send_json(200 if ok else 404, {"ok": ok, "key": key})
            return

        self._send_json(404, {"error": f"未知路由 /{route}"})


class Panel:
    """127.0.0.1 上的管理面板。不转发、不代理、不建隧道。"""

    def __init__(self, guard, host: str = "127.0.0.1", port: int = 9939,
                 control_token: str = ""):
        self.guard = guard
        self.host = host
        self.control_token = control_token
        self.journal = getattr(guard, "journal", None)
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._want_port = port
        self.calls = 0
        self.port_fallback = False

    # ---------- 生命周期 ----------
    def start(self) -> int:
        handler = type("BoundHandler", (_Handler,), {"panel": self})
        self._srv = self._bind(handler)
        self._thread = threading.Thread(target=self._srv.serve_forever,
                                        name="pyladon-panel", daemon=True)
        self._thread.start()
        return self.port

    def _bind(self, handler):
        try:
            return _Server((self.host, self._want_port), handler)
        except OSError as e:
            if not self._want_port:
                raise
            print(f"[panel] 端口 {self._want_port} 不可用（{e}），回退随机",
                  flush=True)
            self.port_fallback = True
            return _Server((self.host, 0), handler)

    def stop(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None

    @property
    def port(self) -> int:
        return self._srv.server_address[1] if self._srv else 0

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    # ---------- 界面 ----------
    def _webui_dirs(self) -> list[Path]:
        """webui 目录的候选位置：打包后 _MEIPASS → exe 同级 → 源码。"""
        import sys
        here = Path(__file__).resolve().parent
        cands: list[Path] = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            cands.append(Path(meipass) / "webui")
        if getattr(sys, "frozen", False):
            cands.append(Path(sys.executable).parent / "webui")
        cands.append(here.parent / "webui")
        cands.append(here.parent.parent / "webui")
        return cands

    def app_html(self) -> str | None:
        for d in self._webui_dirs():
            try:
                return (d / "index.html").read_text(encoding="utf-8")
            except OSError:
                continue
        return None

    # 只允许取主题样式，别把整个目录暴露出去
    _CSS_WHITELIST = ("theme-vars.css", "layout.css")

    def static_css(self, name: str) -> str | None:
        if name not in self._CSS_WHITELIST:
            return None
        for d in self._webui_dirs():
            try:
                return (d / "octop-theme" / name).read_text(encoding="utf-8")
            except OSError:
                continue
        return None

    def stats(self) -> dict:
        return {"calls": self.calls, "base_url": self.base_url,
                "port_fallback": self.port_fallback}
