"""A local HTTP server that answers with recorded responses, for testing modules without a network."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body or b"null")


@dataclass
class Response:
    status: int = 200
    body: Any = ""
    headers: dict[str, str] = field(default_factory=dict)


Handler = Callable[[Request], Response]


class RecordedServer:
    """Routes are (method, path) -> Response or a function of the Request. Every request is kept."""

    def __init__(self, routes: dict[tuple[str, str], Response | Handler] | None = None):
        self.routes: dict[tuple[str, str], Response | Handler] = dict(routes or {})
        self.requests: list[Request] = []
        server = self

        class _H(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _handle(self) -> None:
                url = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                req = Request(self.command, url.path, parse_qs(url.query), dict(self.headers), self.rfile.read(length))
                server.requests.append(req)
                route = server.routes.get((self.command, url.path)) or server.routes.get((self.command, "*"))
                if route is None:
                    resp = Response(404, {"message": "Not Found"})
                else:
                    resp = route(req) if callable(route) else route
                body = resp.body
                if not isinstance(body, (bytes, str)):
                    body = json.dumps(body)
                    resp.headers.setdefault("Content-Type", "application/json")
                data = body.encode() if isinstance(body, str) else body
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _handle

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
