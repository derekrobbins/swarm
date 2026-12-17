"""The web UI's HTTP server: access checks, routing and redirects over the `Swarm` facade.

It is an operator interface beside the command line (ADR 0016). Anyone who reaches it acts
as the operator, so every request is checked before it is routed: its `Host` must name an
address Swarm serves (on a wildcard address, any), which stops a page on another site
reaching it through DNS rebinding; a `POST` must come from the UI's own origin, the host and
port its `Host` names, since any page the operator's browser visits can post to a loopback
port; and with a token, every page but the sign-in and the static files needs the session
cookie, which is checked before a form is read.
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
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any, Callable, cast
from urllib.parse import parse_qs, quote, unquote, urlsplit

from swarm.app import Swarm
from swarm.errors import SwarmError
from swarm.items import item_ref
from swarm.web import api, pages
from swarm.web.feed import Feed
from swarm.web.static_files import CONTENT_TYPES, Export

NOTHING = "Nothing is at this address."
NOT_SERVED = "This address is not one Swarm serves."
WRONG_TOKEN = "That is not the token."
COOKIE = "swarm_web"
MAX_BODY = 1024 * 1024
HTML = "text/html; charset=utf-8"
NOT_BUILT = "The web UI is not built. Run ./install.sh from the Swarm checkout."
# On every response: no script or style from anywhere but the UI, no page inside another
# site's frame (where one tricked click would post with the UI's own origin), and nothing kept
# by a cache.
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


def _static() -> Traversable:
    return resources.files("swarm.web") / "static"


def _fields(body: bytes) -> dict[str, str]:
    """A form's fields, the first value of each; a browser sends a line break as \\r\\n."""
    parsed = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {name: values[0].replace("\r\n", "\n") for name, values in parsed.items()}


def _integer(value: str, name: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise SwarmError(f"{name} must be a whole number")
    return int(value)


def _is_local(target: str) -> bool:
    """Whether a form's `next` is a path on this server: one slash, no backslash (a browser
    reads `/\\` as `//`), and nothing that could break a header."""
    return target.startswith("/") and not target.startswith("//") and target.isascii() and target.isprintable() \
        and "\\" not in target


class WebServer:
    def __init__(self, swarm: Swarm, host: str, port: int, token: str | None = None,
                 static_root: Path | None = None):
        self.swarm = swarm
        self.host = host
        self.port = port
        self.token = token
        # With an export to serve, every page is a file from it; without, the server-rendered pages.
        self.export = None if static_root is None else Export(static_root)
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

    def do_POST(self) -> None:
        self._handle("POST")

    @property
    def _web(self) -> WebServer:
        return cast(_Server, self.server).web

    def _handle(self, method: str) -> None:
        try:
            self._check_and_route(method)
        except _HangUp:
            raise  # the browser hung up, so there is no one to show a page to
        except Exception as e:
            self._page(500, "Swarm", "", error=f"Swarm hit an error: {type(e).__name__}: {e}")

    def _check_and_route(self, method: str) -> None:
        web = self._web
        path = urlsplit(self.path).path
        host = self.headers.get("Host", "")
        if not web.serves(host):
            return self._page(403, "Swarm", "", error=NOT_SERVED)
        if method == "POST" and not _same_origin(self.headers.get("Origin"), host):
            return self._page(403, "Swarm", "", error=NOT_SERVED)
        if method == "GET" and path.startswith("/api/"):
            return self._api(path, urlsplit(self.path).query)
        if method == "GET" and web.export is not None and path != "/favicon.ico":
            return self._serve_export(web.export, path)
        # Before the body is read, so a client without the session cannot make the server read one.
        if not web.signed_in(self.headers.get("Cookie", "")) and path != "/sign-in" \
                and not (method == "GET" and (path == "/favicon.ico" or path.startswith("/static/"))):
            if method == "POST" or path == "/poll":
                return self._page(401, "Sign in", pages.sign_in(), page="sign-in")
            return self._redirect("/sign-in")
        body = b""
        if method == "POST":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                return self._page(400, "Swarm", "", error="The request did not say how long it is.")
            if length > MAX_BODY:
                return self._page(413, "Swarm", "", error="The form is too large.")
            body = self.rfile.read(length)
        self._route(method, path, body)

    def _route(self, method: str, path: str, body: bytes) -> None:
        web = self._web
        if path == "/sign-in":
            if web.token is None:
                return self._redirect("/")
            if method == "POST":
                return self._sign_in(body)
            return self._page(200, "Sign in", pages.sign_in(), page="sign-in")
        if method == "GET" and path == "/favicon.ico":
            return self._send(204, b"", None)  # the page names its own icon; this keeps the console quiet
        if method == "GET" and path == "/poll":
            return self._poll(urlsplit(self.path).query)
        if method == "GET" and path.startswith("/static/"):
            return self._static(path.removeprefix("/static/"))
        if method == "GET":
            if not self._show(self.path):
                self._not_found()
            return
        if method == "POST":
            return self._post(path, _fields(body))
        self._not_found()

    def _show(self, target: str, status: int = 200, notice: str | None = None) -> bool:
        """Send the page a `GET` of `target` would, with a notice in it if given; False, having
        sent nothing, when `target` names no such page."""
        swarm = self._web.swarm
        parts = urlsplit(target)
        path = parts.path
        seq, lines = self._web.feed.since()  # first, so the page is at least as new as its number
        projects = swarm.status()
        attention = api.attention(projects)
        if path == "/":
            machines: dict[str, dict[str, Any]] = {}
            for p in projects:
                try:
                    machines[p["project"]] = swarm.machine(p["project"])
                except SwarmError:
                    continue  # removed since `status` listed it
            shown = [p for p in projects if p["project"] in machines]
            self._page(status, "Swarm", pages.home(shown, machines, lines), attention=attention, error=notice,
                       seq=seq, page="home")
            return True
        m = re.fullmatch(r"/p/([^/]+)(?:/(\d+))?", path)
        if m is None:
            return False
        name, number = unquote(m[1]), None if m[2] is None else int(m[2])
        crumbs = [(name, f"/p/{quote(name, safe='')}")]
        try:
            (project,) = swarm.status(name)
            machine = swarm.machine(name)
            if number is None:
                query = parse_qs(parts.query)
                board = query.get("view") == ["board"]
                body = pages.project_board(project, machine, show_empty=query.get("empty") == ["show"]) if board \
                    else pages.project_tree(project, machine)
                title, kind = name, "board" if board else "tree"
            else:
                entry = next((i for i in project["items"] if i["number"] == number), None)
                if entry is None:
                    return False
                body = pages.item(entry, swarm.history(item_ref(name, number)), machine, project["items"])
                title, kind = f"#{number} {entry['title']}", "item"
                crumbs.append((f"#{number}", f"{crumbs[0][1]}/{number}"))
        except SwarmError:
            return False
        self._page(status, title, body, attention=attention, seq=seq, crumbs=crumbs, page=kind,
                   error=notice if notice is not None else project["error"])
        return True

    def _api(self, path: str, query: str) -> None:
        """A JSON view. Answers in JSON whatever goes wrong, so the page never reads HTML as data."""
        web = self._web
        if not web.signed_in(self.headers.get("Cookie", "")):
            return self._json(401, {"error": "Sign in first."})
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
        except LookupError:
            self._json(404, {"error": NOTHING})
        except _HangUp:
            raise
        except Exception as e:
            self._json(500, {"error": str(e)})

    def _json(self, status: int, payload: Any) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _poll(self, query: str) -> None:
        """What was recorded after the number given, and how much needs the operator."""
        after = parse_qs(query).get("after", [""])[0]
        seq, lines = self._web.feed.since(int(after) if re.fullmatch(r"[0-9]{1,18}", after) else None)
        answer = {"seq": seq, "lines": lines, "attention": api.attention(self._web.swarm.status())}
        self._send(200, json.dumps(answer).encode("utf-8"), "application/json")

    # Commands: each acts on the project or item its path names, and nothing else.

    def _post(self, path: str, fields: dict[str, str]) -> None:
        swarm = self._web.swarm
        if path == "/projects":
            name = fields.get("name", "").strip()
            return self._do(fields, "/", lambda: swarm.new_project(name), done=f"/p/{quote(name, safe='')}")
        m = re.fullmatch(r"/p/([^/]+)/(?:(\d+)/)?(remove|retry|impact|command/[^/]+)", path)
        if m is None:
            return self._not_found()
        project, number, action = unquote(m[1]), m[2], m[3]
        try:
            swarm.project_row(project)
        except SwarmError:
            return self._not_found()
        here = f"/p/{quote(project, safe='')}"
        if number is None:
            if action == "remove":
                return self._do(fields, here, lambda: self._remove(project, fields), done="/")
            if action.startswith("command/"):
                command = unquote(action.removeprefix("command/"))
                return self._do(fields, here, lambda: swarm.command(command, project, text=fields.get("text") or None))
            return self._not_found()
        ref = item_ref(project, int(number))
        here = f"{here}/{int(number)}"
        if action == "retry":
            return self._do(fields, here, lambda: swarm.retry(ref))
        if action == "impact":
            return self._do(fields, here, lambda: swarm.set_impact(ref, _integer(fields.get("impact", ""), "impact")))
        if action.startswith("command/"):
            command = unquote(action.removeprefix("command/"))
            return self._do(fields, here, lambda: self._command(command, ref, fields))
        self._not_found()

    def _command(self, command: str, ref: str, fields: dict[str, str]) -> None:
        """A `set` or `move` command: the operator's own words if there are any, else the option."""
        text = fields.get("text", "")
        if text.strip():
            self._web.swarm.command(command, ref, text=text)
        elif fields.get("option", ""):
            self._web.swarm.command(command, ref, option=_integer(fields["option"], "option"))
        else:
            self._web.swarm.command(command, ref)

    def _remove(self, project: str, fields: dict[str, str]) -> None:
        swarm = self._web.swarm
        if fields.get("confirm", "") != project:
            raise SwarmError(f"Type {project} to confirm; nothing was removed")
        (status,) = swarm.status(project)
        held = [f"#{i['number']}" for i in status["items"] if i["claimed"]]
        if held:
            raise SwarmError(
                f"Workers are on {', '.join(held)}. Remove {project} here once they finish, "
                f"or stop swarm run and use: swarm remove {project}"
            )
        swarm.remove_project(project, delete_folder=fields.get("delete_folder") == "yes")

    def _do(self, fields: dict[str, str], here: str, act: Callable[[], Any], done: str | None = None) -> None:
        """Run one command. Success is a redirect, to `done` or else back to the page it was
        sent from; a refusal is that page again with the reason. A page named by the form is
        used only if it is a path on this server."""
        back = fields.get("next", "")
        back = back if _is_local(back) else here
        try:
            act()
        except SwarmError as e:
            message = str(e)
        else:
            return self._redirect(done if done is not None else back)
        if not (self._show(back, 400, message) or self._show(here, 400, message)):
            self._page(400, "Swarm", "", error=message)

    def _sign_in(self, body: bytes) -> None:
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        if self._web.is_token((fields.get("token") or [""])[0]):
            return self._redirect("/", cookie=self._web.session_cookie())
        self._page(401, "Sign in", pages.sign_in(), error=WRONG_TOKEN, page="sign-in")

    def _static(self, name: str) -> None:
        # Only the names the directory lists, so no path can reach a file outside it.
        files = {f.name: f for f in _static().iterdir() if f.is_file()}
        if name not in files:
            return self._not_found()
        suffix = name[name.rfind("."):] if "." in name else ""
        self._send(200, files[name].read_bytes(), CONTENT_TYPES.get(suffix, "application/octet-stream"))

    def _serve_export(self, export: Export, path: str) -> None:
        """A page or asset of the static export; the export's own 404 page for anything else."""
        if not export.is_built():
            page = f"<!doctype html><title>Swarm</title><p>{NOT_BUILT}</p>"
            return self._send(503, page.encode("utf-8"), HTML)
        file, status = export.find(path), 200
        if file is None:
            file, status = export.find("/404"), 404
        if file is None:
            return self._send(404, b"Nothing is at this address.", "text/plain; charset=utf-8")
        csp = None
        if file.suffix == ".html":
            scripts = "".join(f" {h}" for h in export.script_hashes(file))
            csp = f"default-src 'self'; script-src 'self'{scripts}; frame-ancestors 'none'"
        self._send(status, file.read_bytes(), CONTENT_TYPES.get(file.suffix, "application/octet-stream"), csp=csp)

    def _not_found(self) -> None:
        self._page(404, "Swarm", "", error=NOTHING)

    def _page(self, status: int, title: str, body: str, attention: int = 0, error: str | None = None,
              seq: int | None = None, crumbs: list[tuple[str, str]] | None = None, page: str = "") -> None:
        document = pages.layout(title, body, attention, error, seq, crumbs or (), page)
        self._send(status, document.encode("utf-8"), HTML)

    def _redirect(self, location: str, cookie: str | None = None) -> None:
        headers = {"Location": location}
        if cookie is not None:
            headers["Set-Cookie"] = cookie
        self._send(303, b"", None, headers)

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
            self.wfile.write(data)
        except (ConnectionError, TimeoutError) as e:  # a timeout: the browser stopped reading
            raise _HangUp from e
