"""The tool bridge: serves tools that live in Swarm's process to harness workers.

Web search and module-supplied tools run inside the orchestrator, where the modules and
any credentials are. An harness worker reaches them over a localhost HTTP endpoint with a
token that is valid for one run and only for the tools that run's skill declares, so the
worker never holds credentials (ADR 0007).
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from swarm.modules.contracts import BridgedTool

ToolHandler = Callable[[str, dict[str, Any]], Any]

SEARCH_WEB_TOOL: BridgedTool = {
    "name": "search_web",
    "description": "Search the web. Returns results with title, url and snippet.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to search for."},
            "limit": {"type": "integer", "description": "Most results to return.", "default": 8},
        },
        "required": ["query"],
    },
}
FETCH_PAGE_TOOL: BridgedTool = {
    "name": "fetch_page",
    "description": "Fetch a web page as text. Only quotes from pages fetched with this tool can back a finding.",
    "parameters": {
        "type": "object",
        "properties": {"url": {"type": "string", "description": "The page to fetch."}},
        "required": ["url"],
    },
}


class ToolBridge:
    def __init__(self) -> None:
        self._grants: dict[str, tuple[set[str], ToolHandler]] = {}
        self._lock = threading.Lock()
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                token = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                with bridge._lock:
                    grant = bridge._grants.get(token)
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    name = body.get("name")
                    if grant is None or name not in grant[0]:
                        self._reply(403, {"error": f"tool {name!r} is not available to this worker"})
                        return
                    self._reply(200, {"result": grant[1](name, body.get("args") or {})})
                except Exception as e:
                    self._reply(200, {"error": f"{type(e).__name__}: {e}"})

            def _reply(self, status: int, payload: Any) -> None:
                data = json.dumps(payload, default=str).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}/tool"

    def grant(self, tools: set[str], handler: ToolHandler) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._grants[token] = (tools, handler)
        return token

    def revoke(self, token: str) -> None:
        with self._lock:
            self._grants.pop(token, None)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
