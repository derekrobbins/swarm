"""The web UI's HTTP server: access checks, routing and redirects over the `Swarm` facade.

It is an operator interface beside the command line (ADR 0016). Anyone who reaches it acts
as the operator, so every request is checked before it is routed: its `Host` must name an
address Swarm serves, which stops a page on another site reaching it through DNS
rebinding; a `POST` must come from the UI's own origin, since any page the operator's
browser visits can post to a loopback port; and with a token, every page but the sign-in
needs the session cookie.
"""

from __future__ import annotations

import hmac
import ipaddress
import re
import secrets
import socket
import sys
import threading
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any, cast
from urllib.parse import parse_qs, unquote, urlsplit

from swarm.app import Swarm
from swarm.errors import SwarmError
from swarm.items import item_ref
from swarm.web import pages

NOT_SERVED = "This address is not one Swarm serves."
WRONG_TOKEN = "That is not the token."
COOKIE = "swarm_web"
MAX_BODY = 1024 * 1024
HTML = "text/html; charset=utf-8"
STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
# On every response: no script or style from anywhere but the UI, and nothing kept by a cache.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


def _bracketed(host: str) -> str:
    """The host as a URL or `Host` header names it: an IPv6 address in brackets."""
    return f"[{host}]" if ":" in host else host


def _is_wildcard(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def _static() -> Traversable:
    return resources.files("swarm.web") / "static"


def _attention(projects: list[dict[str, Any]]) -> int:
    """How many things wait for the operator: items needing attention, and unreadable projects."""
    return sum(1 for p in projects if p["error"]) + sum(1 for p in projects for i in p["items"] if i["attention"])


class WebServer:
    def __init__(self, swarm: Swarm, host: str, port: int, token: str | None = None):
        self.swarm = swarm
        self.host = host
        self.port = port
        self.token = token
        # One session per server: signing in again gets the same cookie, and a restart ends it.
        self._session = secrets.token_urlsafe(32)
        self._hosts: frozenset[str] = frozenset()
        self._server: _Server | None = None

    @property
    def url(self) -> str:
        return f"http://{_bracketed(self.host)}:{self.port}"

    def start(self) -> None:
        try:
            server = _Server(self, (self.host, self.port))
        except OSError as e:
            raise SwarmError(f"cannot serve the web UI on {self.host}:{self.port}: {e.strerror or e}") from e
        self.port = int(server.server_address[1])
        names = ("localhost", "127.0.0.1", "[::1]", _bracketed(self.host).lower())
        self._hosts = frozenset(f"{name}:{self.port}" for name in names)
        self._server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def serves(self, host: str) -> bool:
        """Whether a `Host` header names this server. A wildcard address accepts any name,
        since the one the browser used cannot be known; such a server always has a token."""
        return bool(host) and (_is_wildcard(self.host) or host.lower() in self._hosts)

    def signed_in(self, cookie_header: str) -> bool:
        if self.token is None:
            return True
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except CookieError:
            return False
        morsel = cookie.get(COOKIE)
        return morsel is not None and hmac.compare_digest(morsel.value.encode(), self._session.encode())

    def is_token(self, given: str) -> bool:
        return self.token is not None and hmac.compare_digest(given.encode(), self.token.encode())

    def session_cookie(self) -> str:
        return f"{COOKIE}={self._session}; HttpOnly; SameSite=Strict; Path=/"


class _Server(ThreadingHTTPServer):
    # On Windows this option would let it open a port another program is listening on.
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def __init__(self, web: WebServer, address: tuple[str, int]):
        self.web = web
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, _Handler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A browser that hangs up is not an error worth a traceback in swarm run's output.
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def end_headers(self) -> None:
        # Here rather than in _send, so the standard library's own error responses carry them too.
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    @property
    def _web(self) -> WebServer:
        return cast(_Server, self.server).web

    def _handle(self, method: str) -> None:
        try:
            self._check_and_route(method)
        except ConnectionError:
            raise  # the browser hung up, so there is no one to show a page to
        except Exception as e:
            self._page(500, "Swarm", "", error=f"Swarm hit an error: {type(e).__name__}: {e}")

    def _check_and_route(self, method: str) -> None:
        web = self._web
        path = urlsplit(self.path).path
        host = self.headers.get("Host", "")
        if not web.serves(host):
            return self._page(403, "Swarm", "", error=NOT_SERVED)
        body = b""
        if method == "POST":
            if self.headers.get("Origin") != f"http://{host}":
                return self._page(403, "Swarm", "", error=NOT_SERVED)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                return self._page(400, "Swarm", "", error="The request did not say how long it is.")
            if length > MAX_BODY:
                return self._page(413, "Swarm", "", error="The form is too large.")
            body = self.rfile.read(length)
        if not web.signed_in(self.headers.get("Cookie", "")) and path != "/sign-in" and not path.startswith("/static/"):
            if method == "POST" or path == "/poll":
                return self._page(401, "Sign in", pages.sign_in())
            return self._redirect("/sign-in")
        self._route(method, path, body)

    def _route(self, method: str, path: str, body: bytes) -> None:
        web = self._web
        if path == "/sign-in":
            if web.token is None:
                return self._redirect("/")
            if method == "POST":
                return self._sign_in(body)
            return self._page(200, "Sign in", pages.sign_in())
        if method == "GET" and path == "/":
            projects = web.swarm.status()
            return self._page(200, "Swarm", pages.home(projects), attention=_attention(projects))
        if method == "GET" and (m := re.fullmatch(r"/p/([^/]+)(?:/(\d+))?", path)):
            board = parse_qs(urlsplit(self.path).query).get("view") == ["board"]
            return self._project_or_item(unquote(m[1]), None if m[2] is None else int(m[2]), board)
        if method == "GET" and path.startswith("/static/"):
            return self._static(path.removeprefix("/static/"))
        self._not_found()

    def _project_or_item(self, name: str, number: int | None, board: bool = False) -> None:
        swarm = self._web.swarm
        try:
            (project,) = swarm.status(name)
            if number is None:
                body = pages.project_board(project, swarm.machine(name)) if board else pages.project_tree(project)
                return self._page(200, name, body, error=project["error"])
            entry = next((i for i in project["items"] if i["number"] == number), None)
            if entry is None:
                return self._not_found()
            history = swarm.history(item_ref(name, number))
        except SwarmError:
            return self._not_found()
        title = f"#{number} {entry['title']}"
        self._page(200, title, pages.item(entry, history), error=project["error"])

    def _sign_in(self, body: bytes) -> None:
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        if self._web.is_token((fields.get("token") or [""])[0]):
            return self._redirect("/", cookie=self._web.session_cookie())
        self._page(401, "Sign in", pages.sign_in(), error=WRONG_TOKEN)

    def _static(self, name: str) -> None:
        # Only the names the directory lists, so no path can reach a file outside it.
        files = {f.name: f for f in _static().iterdir() if f.is_file()}
        if name not in files:
            return self._not_found()
        suffix = name[name.rfind("."):] if "." in name else ""
        self._send(200, files[name].read_bytes(), STATIC_TYPES.get(suffix, "application/octet-stream"))

    def _not_found(self) -> None:
        self._page(404, "Swarm", "", error="Nothing is at this address.")

    def _page(self, status: int, title: str, body: str, attention: int = 0, error: str | None = None) -> None:
        self._send(status, pages.layout(title, body, attention, error).encode("utf-8"), HTML)

    def _redirect(self, location: str, cookie: str | None = None) -> None:
        headers = {"Location": location}
        if cookie is not None:
            headers["Set-Cookie"] = cookie
        self._send(303, b"", None, headers)

    def _send(self, status: int, data: bytes, content_type: str | None, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        if content_type is not None:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)
