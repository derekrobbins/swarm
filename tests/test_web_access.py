"""Who the web UI answers, and how it answers when something is wrong."""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from driver import Driver, WebClient
from swarm.app import Swarm

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


@pytest.fixture
def web(h):
    with h.web() as web:
        yield web


def test_the_pages_and_the_api_are_served_on_loopback_without_a_login(web):
    page = web.raw("/")
    assert page.status_code == 200 and "<!-- index -->" in page.text
    assert page.headers["content-security-policy"] == "default-src 'self'; script-src 'self'; frame-ancestors 'none'"
    data = web.raw("/api/home")
    assert data.status_code == 200 and "projects" in data.json()
    for r in (page, data):
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    assert data.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"


@pytest.mark.parametrize("path", ["/", "/api/home"])
def test_a_request_for_another_host_is_refused(web, path):
    r = web.raw(path, Host="evil.example:8377")
    assert r.status_code == 403 and "This address is not one Swarm serves." in r.text


@pytest.mark.parametrize("headers", [{"Origin": "http://evil.example"}, {"Origin": ""}, {"Origin": "null"}])
def test_a_post_from_another_origin_is_refused_and_changes_nothing(h, web, headers):
    assert web.send("/api/projects", {"name": "shop"}, headers=headers)[0] == 403
    assert web.send("/api/sign-in", {"token": "x"}, headers=headers)[0] == 403
    assert [p["project"] for p in h.status()] == ["app"]


def test_a_post_without_an_origin_is_refused(h, web):
    assert httpx.post(f"{web.url}/api/sign-in", json={"token": "x"}).status_code == 403
    assert httpx.post(f"{web.url}/api/projects", json={"name": "shop"}).status_code == 403
    assert [p["project"] for p in h.status()] == ["app"]


@pytest.fixture
def wildcard(h):
    """A web UI on a wildcard host, which always has a token, reached as a proxy would."""
    with h.web(token="s3cret", host="0.0.0.0") as web:
        yield web


def test_a_wildcard_host_answers_any_host(wildcard):
    assert "<!-- sign-in -->" in wildcard.raw("/sign-in", Host="swarm.example.com").text
    assert wildcard.raw("/sign-in", Host="10.0.0.7:9000").status_code == 200


@pytest.mark.parametrize("host, origin", [
    ("swarm.example.com", "https://swarm.example.com"),
    ("Swarm.Example.com", "https://swarm.example.COM"),
    ("swarm.example.com:443", "https://swarm.example.com"),
    ("swarm.example.com", "https://swarm.example.com:443"),
    ("swarm.example.com", "http://swarm.example.com"),
    ("swarm.example.com:8377", "http://swarm.example.com:8377"),
    ("[::1]:8377", "https://[::1]:8377"),
])
def test_a_post_whose_origin_names_its_host_is_accepted_behind_a_tls_proxy(wildcard, host, origin):
    assert wildcard.send("/api/sign-in", {"token": "s3cret"}, headers={"Host": host, "Origin": origin}) \
        == (200, {"ok": True})
    assert "swarm_web=" in wildcard.last_set_cookie


@pytest.mark.parametrize("host, origin", [
    ("swarm.example.com", "https://evil.example.com"),
    ("swarm.example.com", "https://swarm.example.com:8443"),
    ("swarm.example.com:443", "http://swarm.example.com"),
    ("swarm.example.com", "ftp://swarm.example.com"),
    ("swarm.example.com", "https://evil.example@swarm.example.com"),
    ("swarm.example.com", "https://swarm.example.com/x"),
    ("swarm.example.com", "null"),
])
def test_a_post_whose_origin_names_another_host_is_refused(wildcard, host, origin):
    status, _ = wildcard.send("/api/sign-in", {"token": "s3cret"}, headers={"Host": host, "Origin": origin})
    assert status == 403 and wildcard.last_set_cookie == ""


def test_an_unknown_path_is_not_found(web):
    r = web.raw("/nope")
    assert r.status_code == 404 and "<!-- 404 -->" in r.text
    assert web.api("/api/nope") == (404, {"error": "Nothing is at this address."})
    assert web.send("/api/nope", {}) == (404, {"error": "Nothing is at this address."})
    assert web.send("/nope", {}) == (404, {"error": "Nothing is at this address."})


def test_an_error_inside_a_handler_is_a_json_500_and_the_server_keeps_serving(web, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(Swarm, "status", lambda *a, **k: 1 / 0)
        assert web.api("/api/home") == (500, {"error": "division by zero"})
    assert web.api("/api/home")[0] == 200


def test_a_browser_that_hangs_up_leaves_no_trace_and_the_server_keeps_serving(web, capfd):
    host = web.url.removeprefix("http://")
    address, port = host.rsplit(":", 1)
    with socket.create_connection((address, int(port))) as browser:
        browser.sendall(f"GET /api/home HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        # Closing with no linger resets the connection, so the server's reply cannot be written.
        browser.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    assert web.api("/api/home")[0] == 200
    # The dropped request is answered on a thread of its own: give it time to print, if it would.
    time.sleep(0.5)
    assert capfd.readouterr().err == ""


def test_with_a_token_the_api_needs_the_sign_in_and_the_pages_do_not(h):
    with h.web(token="s3cret") as web:
        assert web.api("/api/home") == (401, {"error": "Sign in first."})
        assert "<!-- index -->" in web.raw("/").text and "<!-- sign-in -->" in web.raw("/sign-in").text
        assert web.send("/api/sign-in", {"token": "nope"}) == (401, {"error": "That is not the token."})
        assert web.last_set_cookie == ""
        assert web.send("/api/sign-in", {"token": "s3cret"}) == (200, {"ok": True})
        cookie = web.last_set_cookie
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie and "s3cret" not in cookie
        assert web.api("/api/home")[0] == 200


def test_signing_in_with_a_token_that_is_not_text_is_refused(h):
    with h.web(token="s3cret") as web:
        assert web.send("/api/sign-in", {"token": 5})[0] == 400
        assert web.send("/api/sign-in", {})[0] == 401
        assert web.last_set_cookie == ""


@pytest.fixture
def taken():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        yield s.getsockname()[1]


def test_run_refuses_to_start_when_the_port_cannot_be_opened(h, taken):
    h.write_central(web={"host": "127.0.0.1", "port": taken})
    assert f"swarm: cannot serve the web UI on 127.0.0.1:{taken}: " in h.cli("run", expect=1)


def test_run_until_idle_serves_no_web_ui(h, taken):
    h.write_central(web={"host": "127.0.0.1", "port": taken})
    h.cli("run", "--until-idle")


def test_run_refuses_to_start_without_the_tokens_variable(h, taken, monkeypatch):
    monkeypatch.delenv("SWARM_WEB_TOKEN", raising=False)
    h.write_central(web={"host": "0.0.0.0", "port": taken, "token": {"env": "SWARM_WEB_TOKEN"}})
    assert "web: token comes from the environment variable SWARM_WEB_TOKEN, which is not set" in h.cli("run", expect=1)


def test_swarm_run_serves_the_web_ui_until_it_is_stopped(h):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    h.write_central(web={"host": "127.0.0.1", "port": port})
    run = subprocess.Popen([sys.executable, "-m", "swarm.cli", "run"], stdout=subprocess.PIPE, text=True,
                           env={**os.environ, "SWARM_HOME": str(h.home)})
    try:
        assert run.stdout is not None
        assert run.stdout.readline().strip() == f"Web UI: http://127.0.0.1:{port}/"
        assert httpx.get(f"http://127.0.0.1:{port}/api/home").status_code == 200
    finally:
        run.terminate()
        try:
            run.wait(10)
        except subprocess.TimeoutExpired:
            run.kill()
            run.wait()
        if run.stdout is not None:
            run.stdout.close()
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"http://127.0.0.1:{port}/")


def test_a_cookie_that_cannot_be_parsed_does_not_hide_the_session(h):
    with h.web(token="s3cret") as web:
        web.send("/api/sign-in", {"token": "s3cret"})
        session = web.last_set_cookie.split(";")[0]
        with WebClient(web.url) as browser:
            assert browser.api("/api/home", Cookie=f"theme=dark mode; {session}")[0] == 200
            assert browser.api("/api/home", Cookie=f'bad"one=x; {session}')[0] == 200


def test_without_the_session_a_post_is_refused_before_its_body_is_read(h):
    with h.web(token="s3cret") as web:
        host = web.url.removeprefix("http://")
        address, port = host.rsplit(":", 1)
        with socket.create_connection((address, int(port)), timeout=5) as browser:
            # The body is announced and never sent: a server that waited for it would not answer.
            browser.sendall(f"POST /api/projects HTTP/1.1\r\nHost: {host}\r\nOrigin: {web.url}\r\n"
                            "Content-Type: application/json\r\nContent-Length: 1000000\r\n\r\n".encode())
            assert browser.recv(64).startswith(b"HTTP/1.0 401")


def test_without_the_session_a_command_changes_nothing(h):
    with h.web(token="s3cret") as web:
        assert web.send("/api/p/app/command/propose", {"text": "sneaky"}) == (401, {"error": "Sign in first."})
        assert h.items() == []


def test_with_a_token_poll_needs_the_session(h):
    with h.web(token="s3cret") as web:
        assert web.api("/api/poll") == (401, {"error": "Sign in first."})


def test_there_is_no_icon_and_asking_needs_no_session(h):
    with h.web() as web:
        assert web.raw("/favicon.ico").status_code == 204
    with h.web(token="s3cret") as web:
        assert web.raw("/favicon.ico").status_code == 204


def test_an_icon_in_the_export_is_served_without_a_session(h, tmp_path):
    export = tmp_path / "out"
    export.mkdir()
    (export / "index.html").write_text("<html></html>")
    (export / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    with h.web(token="s3cret", static_root=export) as web:
        r = web.raw("/favicon.ico")
        assert r.status_code == 200 and r.content == b"\x00\x00\x01\x00"
        assert r.headers["content-type"] == "image/x-icon"


def test_the_server_serves_the_packages_export_by_default(h):
    import swarm.web
    from swarm.web.server import WebServer

    facade = Swarm()
    try:
        server = WebServer(facade, "127.0.0.1", 0)
        assert server.export.root == Path(swarm.web.__file__).resolve().parent / "static"
    finally:
        facade.close()


@pytest.mark.parametrize("path", ["/api/home", "/api/p/nope"])
def test_head_of_the_api_has_the_get_status_and_no_body(web, path):
    head = web.head(path)
    assert head.status_code == web.raw(path).status_code and head.content == b""


@pytest.mark.parametrize("path", ["/", "/api/home"])
def test_head_for_another_host_is_refused(web, path):
    assert web.head(path, Host="evil.example:8377").status_code == 403


def test_with_a_token_head_of_the_api_needs_the_session(h):
    with h.web(token="secret") as web:
        assert web.head("/api/home").status_code == 401 and web.head("/").status_code == 200
