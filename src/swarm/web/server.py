"""The web UI's HTTP server: access checks, the static export and the JSON API over the `Swarm` facade.

It is an operator interface beside the command line (ADRs 0016 and 0017). Anyone who reaches
it acts as the operator, so every request is checked before it is routed: its `Host` must name
an address Swarm serves (on a wildcard address, any), which stops a page on another site
reaching it through DNS rebinding; a `POST` must come from the UI's own origin, the host and
port its `Host` names, since any page the operator's browser visits can post to a loopback
port; and with a token, everything under `/api/` but the sign-in needs the session cookie,
which is checked before a body is read. The pages themselves are the static export's files,
which hold no data and need no session.
"""

from __future__ import annotations

import hmac
import json
import ipaddress
import re
import secrets
import socket
import sys
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast
from urllib.parse import parse_qs, unquote, urlsplit

from swarm.app import Swarm
from swarm.errors import SwarmError
from swarm.web import api
from swarm.web.feed import Feed
from swarm.web.static_files import CONTENT_TYPES, Export

NOTHING = "Nothing is at this address."
NOT_SERVED = "This address is not one Swarm serves."
SIGN_IN = "Sign in first."
WRONG_TOKEN = "That is not the token."
SEND_JSON = "Send JSON."
COOKIE = "swarm_web"
MAX_BODY = 1024 * 1024
HTML = "text/html; charset=utf-8"
NOT_BUILT = "The web UI is not built. Run ./install.sh from the Swarm checkout."
# Where `install.sh` builds the export: inside the installed package.
STATIC_ROOT = Path(__file__).resolve().parent / "static"
# On every response: no script or style from anywhere but the UI, no page inside another
# site's frame (where one tricked click would post with the UI's own origin), and nothing kept
# by a cache. An exported page also allows its own inline scripts, by hash.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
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


def _same_origin(origin: str | None, host: str) -> bool:
    """Whether a request's `Origin` names the host and port its `Host` header does, without
    case. Either may leave the port out, meaning the default of the origin's scheme, `http` or
    `https`: behind a proxy that adds TLS, `https://name` posts to `Host: name`."""
    if not origin or origin == "null":
        return False
    try:
        sent, named = urlsplit(origin), urlsplit(f"//{host}")
        sent_port, named_port = sent.port, named.port
    except ValueError:
        return False
    if sent.scheme not in ("http", "https") or sent.netloc.count("@") or named.netloc.count("@") \
            or sent.path or sent.query or sent.fragment or named.path or named.query or named.fragment:
        return False
    default = 443 if sent.scheme == "https" else 80
    return bool(sent.hostname) and sent.hostname == named.hostname \
        and (default if sent_port is None else sent_port) == (default if named_port is None else named_port)


def _cookie(header: str, name: str) -> list[str]:
    """The values of every cookie called `name` in a `Cookie` header. Read by hand, since
    another site on this host (cookies ignore ports) may set one a strict parser stops at."""
    pairs = (pair.strip().partition("=") for pair in header.split(";"))
    return [value.strip() for key, sep, value in pairs if sep and key.strip() == name]


class WebServer:
    def __init__(self, swarm: Swarm, host: str, port: int, token: str | None = None,
                 static_root: Path = STATIC_ROOT):
        self.swarm = swarm
        self.host = host
        self.port = port
        self.token = token
        self.export = Export(static_root)
        # One session per server: signing in again gets the same cookie, and a restart ends it.
        self._session = secrets.token_urlsafe(32)
        self._hosts: frozenset[str] = frozenset()
        self._server: _Server | None = None
        self.feed = Feed(swarm.db)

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
        return any(hmac.compare_digest(value.encode(), self._session.encode()) for value in _cookie(cookie_header, COOKIE))

    def is_token(self, given: str) -> bool:
        return self.token is not None and hmac.compare_digest(given.encode(), self.token.encode())

    def session_cookie(self) -> str:
        return f"{COOKIE}={self._session}; HttpOnly; SameSite=Strict; Path=/"


class _HangUp(Exception):
    """The browser went away while the response was being written."""


class _Server(ThreadingHTTPServer):
    # On Windows this option would let it open a port another program is listening on.
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True
    # A browser opening a page asks for its scripts at once over several new connections. The
    # default queue of 5 is too short for that: on macOS the rest are reset, and the page does
    # not boot. The system caps it at its own limit.
    request_queue_size = socket.SOMAXCONN

    def __init__(self, web: WebServer, address: tuple[str, int]):
        self.web = web
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, _Handler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A browser that hangs up is not an error worth a traceback in swarm run's output.
        if isinstance(sys.exc_info()[1], _HangUp):
            return
        super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    timeout = 30  # seconds a client may stay silent before its thread is freed

    def log_message(self, format: str, *args: Any) -> None:
        pass

    _csp: str | None = None  # this response's own policy, set by _send

    def end_headers(self) -> None:
        # Here rather than in _send, so the standard library's own error responses carry them too.
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, self._csp if name == "Content-Security-Policy" and self._csp else value)
        super().end_headers()

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        # Next's client router prefetches pages with HEAD: the GET answer, headers only.
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    @property
    def _web(self) -> WebServer:
        return cast(_Server, self.server).web

    def _handle(self, method: str) -> None:
        """Answers in JSON whatever goes wrong, so the page never reads HTML as data."""
        try:
            self._check_and_route(method)
        except _HangUp:
            raise  # the browser hung up, so there is no one to answer
        except Exception as e:
            self._json(500, {"error": str(e)})

    def _check_and_route(self, method: str) -> None:
        web = self._web
        parts = urlsplit(self.path)
        path = parts.path
        host = self.headers.get("Host", "")
        if not web.serves(host):
            return self._refuse(path, 403, NOT_SERVED)
        if method == "POST" and not _same_origin(self.headers.get("Origin"), host):
            return self._refuse(path, 403, NOT_SERVED)
        if method == "GET":
            if path.startswith("/api/"):
                return self._view(path, parts.query)
            if path == "/favicon.ico" and web.export.find(path) is None:
                return self._send(204, b"", None)  # no icon; this keeps the console quiet
            return self._serve_export(web.export, path)
        # Before the body is read, so a client without the session cannot make the server read one.
        if path != "/api/sign-in" and not web.signed_in(self.headers.get("Cookie", "")):
            return self._json(401, {"error": SIGN_IN})
        if not path.startswith("/api/"):
            return self._json(404, {"error": NOTHING})
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            return self._json(415, {"error": SEND_JSON})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            return self._json(400, {"error": "The request did not say how long it is."})
        if length > MAX_BODY:
            return self._json(413, {"error": "The request is too large."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, RecursionError):  # also a body that is not UTF-8, or nested too deeply
            return self._json(400, {"error": "The request is not valid JSON."})
        if not isinstance(body, dict):
            return self._json(400, {"error": "The request must be a JSON object."})
        if path == "/api/sign-in":
            return self._sign_in(cast(dict[str, Any], body))
        self._command(path, cast(dict[str, Any], body))

    def _view(self, path: str, query: str) -> None:
        """A JSON view of the data a page shows."""
        web = self._web
        if not web.signed_in(self.headers.get("Cookie", "")):
            return self._json(401, {"error": SIGN_IN})
        try:
            if path == "/api/home":
                return self._json(200, api.home(web.swarm, web.feed))
            if path == "/api/poll":
                after = parse_qs(query).get("after", [""])[0]
                return self._json(200, api.poll(web.swarm, web.feed, int(after) if re.fullmatch(r"[0-9]{1,18}", after) else None))
            m = re.fullmatch(r"/api/p/([^/]+)(?:/([0-9]{1,9}))?", path)
            if m is not None:
                name = unquote(m[1])
                return self._json(200, api.project(web.swarm, web.feed, name) if m[2] is None
                                  else api.item(web.swarm, web.feed, name, int(m[2])))
            self._json(404, {"error": NOTHING})
        except api.NotFound:
            self._json(404, {"error": NOTHING})

    def _command(self, path: str, body: dict[str, Any]) -> None:
        """A command: `{"ok": true, ...}`, or `{"error": ...}` with the reason it was refused."""
        try:
            answer = api.run_command(self._web.swarm, path, body)
        except SwarmError as e:
            return self._json(400, {"error": str(e)})
        except api.NotFound:
            return self._json(404, {"error": NOTHING})
        except api.BadRequest as e:
            return self._json(400, {"error": str(e)})
        self._json(200, answer)

    def _sign_in(self, body: dict[str, Any]) -> None:
        token = body.get("token", "")
        if not isinstance(token, str):
            return self._json(400, {"error": "token must be text"})
        web = self._web
        if web.token is None:
            return self._json(200, {"ok": True})  # nothing to sign in to
        if not web.is_token(token):
            return self._json(401, {"error": WRONG_TOKEN})
        self._json(200, {"ok": True}, headers={"Set-Cookie": web.session_cookie()})

    def _serve_export(self, export: Export, path: str) -> None:
        """A page or asset of the static export; the export's own 404 page for anything else."""
        if not export.is_built():
            page = f"<!doctype html><title>Swarm</title><p>{NOT_BUILT}</p>"
            return self._send(503, page.encode("utf-8"), HTML)
        file, status = export.find(path), 200
        if file is None:
            file, status = export.find("/404"), 404
        if file is None:
            return self._send(404, NOTHING.encode("utf-8"), "text/plain; charset=utf-8")
        csp = None
        if file.suffix == ".html":
            scripts = "".join(f" {h}" for h in export.script_hashes(file))
            csp = f"default-src 'self'; script-src 'self'{scripts}; frame-ancestors 'none'"
        self._send(status, file.read_bytes(), CONTENT_TYPES.get(file.suffix, "application/octet-stream"), csp=csp)

    def _refuse(self, path: str, status: int, message: str) -> None:
        """A refusal: JSON to the API, plain text to a browser asking for a page."""
        if path.startswith("/api/"):
            return self._json(status, {"error": message})
        self._send(status, message.encode("utf-8"), "text/plain; charset=utf-8")

    def _json(self, status: int, payload: Any, headers: dict[str, str] | None = None) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", headers)

    def _send(self, status: int, data: bytes, content_type: str | None, headers: dict[str, str] | None = None,
              csp: str | None = None) -> None:
        self._csp = csp
        try:
            self.send_response(status)
            if content_type is not None:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (ConnectionError, TimeoutError) as e:  # a timeout: the browser stopped reading
            raise _HangUp from e
