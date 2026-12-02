"""Small built-in HTTP server: an interactive Cytoscape.js graph of the current and proposed
structures. Edits (rename, move, re-bucket, select) write back to the shared Workspace, so the
TUI sees them. Binds to 127.0.0.1 by default; use an SSH tunnel for remote use:
    ssh -L 8765:127.0.0.1:8765 host   then open http://127.0.0.1:8765
"""

from __future__ import annotations

import json
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import apply as applymod
from . import themes
from .workspace import Workspace

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {"cytoscape.min.js", "3d-force-graph.min.js"}


def _ram() -> str:
    try:
        from .sysinfo import memory
        m = memory()
        return f"{m.available_gb:.0f}/{m.total_gb:.0f}G free"
    except Exception:
        return "–"


def default_hud(ws: Workspace) -> dict[str, str]:
    """HUD fields when no TUI is attached (dirlume serve)."""
    prop = None
    try:
        prop = ws.get()
    except KeyError:
        pass
    conv = ws.naming_for(prop.spec) if prop else ws.naming
    return {"server": ws.llm.provider if ws.llm.active else "none", "model": ws.llm.model if ws.llm.active else "rules only",
            "ram": _ram(), "folder": ws.root, "method": (prop.spec.label() if prop else "–") + f" [{ws.algorithm}]",
            "naming": conv.preset, "version": conv.version_format, "theme": themes.get(ws.theme).name,
            "apply": "copy", "proposal": prop.label if prop else "–",
            "pending": str(sum(1 for f in ws.tree.files if prop.targets.get(f.id, f.rel) != f.rel)) + " changes" if prop and ws.tree else "0 changes",
            "llm": "ready" if ws.llm.active else "off", "op": ws.ops.status_line()}


def make_handler(ws: Workspace, hud=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Dirlume"

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode())

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
                if url.path.startswith("/static/") and url.path[8:] in STATIC_FILES:
                    return self._send(200, (STATIC / url.path[8:]).read_bytes(), "application/javascript; charset=utf-8")
                if url.path == "/api/themes":
                    return self._json([p.to_dict() for p in themes.visible(ws.theme)])
                if url.path == "/api/state":
                    with ws.lock:
                        props = [{"id": p.id, "label": p.label, "stats": p.stats(ws.tree)} for p in ws.proposals] if ws.tree else []
                        return self._json({"root": ws.root, "version": ws.version, "selected": ws.selected,
                                           "note": ws.tree.note if ws.tree else "", "proposals": props,
                                           "theme": themes.get(ws.theme).id, "palette": themes.get(ws.theme).to_dict(),
                                           "hud": (hud or (lambda: default_hud(ws)))(), "ops": ws.ops.snapshot()})
                if url.path in ("/api/graph", "/api/preview") and ws.tree is None:
                    return self._json({"error": "no folder scanned yet"}, 409)
                if url.path == "/api/graph":
                    with ws.lock:
                        return self._json(ws.graph(q.get("which", "current"), q.get("files", "1") == "1"))
                if url.path == "/api/preview":
                    with ws.lock:
                        ops = applymod.plan(ws.tree, ws.get(q.get("which")))
                        return self._json({"text": applymod.preview(ops, 500)})
                return self._json({"error": "not found"}, 404)
            except KeyError as exc:
                return self._json({"error": str(exc)}, 404)
            except (BrokenPipeError, ConnectionResetError):
                return None
            except Exception as exc:
                return self._json({"error": str(exc)}, 500)

        def do_POST(self):
            url = urlparse(self.path)
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json({"error": "JSON required"}, 415)
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != host:
                return self._json({"error": "cross-origin request refused"}, 403)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 1_000_000)) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json({"error": "bad JSON"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "JSON object required"}, 400)
            try:
                with ws.lock:
                    if url.path == "/api/theme":
                        name = themes.canonical(str(body.get("theme", "")))
                        if name not in themes.ALL_BY_ID:
                            return self._json({"error": f"unknown theme {name!r}"}, 400)
                        ws.theme = name
                        ws.touch(data=False)
                        return self._json({"ok": True, "theme": name})
                    if url.path == "/api/select":
                        ws.select_proposal(body["proposal"])
                        return self._json({"ok": True})
                    prop = ws.get(body.get("proposal"))
                    if url.path == "/api/rename":
                        res = prop.rename_file(body["fid"], body["name"]) if body.get("fid") else prop.rename_folder(body["path"], body["name"])
                    elif url.path == "/api/move":
                        res = (prop.move_file(body["fid"], body.get("to", "")) if body.get("fid")
                               else prop.move_folder(body["path"], body.get("to", "")))
                    elif url.path == "/api/rebucket":
                        res = prop.rebucket(body["fid"], body["bucket"]) if body.get("fid") else prop.rebucket_folder(body["path"], body["bucket"])
                    else:
                        return self._json({"error": "not found"}, 404)
                    ws.touch()
                    return self._json({"ok": True, "result": res, "version": ws.version})
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                return self._json({"error": str(exc)}, 400)

    return Handler


class LocalHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer without the reverse-DNS lookup in server_bind.

    http.server calls socket.getfqdn() on bind; on a Mac whose resolver waits on mDNS that blocks for 5+ seconds
    (seen on BotMachine during 1.4 QA), which delayed the TUI start and the test mocks. The name is only cosmetic."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)


class WebServer:
    def __init__(self, ws: Workspace, host: str = "127.0.0.1", port: int = 8765, hud=None):
        self.httpd = LocalHTTPServer((host, port), make_handler(ws, hud))
        self.httpd.daemon_threads = True
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host!s}:{port}/"

    def start(self) -> WebServer:
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
