"""Who the web UI answers, and how it answers when something is wrong."""

from __future__ import annotations

import socket
import struct
import sys
import time

import pytest

from driver import Driver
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


def test_the_home_page_is_served_on_loopback_without_a_login(web):
    page = web.get("/")
    assert page.status == 200 and page.has("projects")
    assert page.headers["content-security-policy"] == "default-src 'self'"
    assert page.headers["x-content-type-options"] == "nosniff" and page.headers["cache-control"] == "no-store"


def test_a_request_for_another_host_is_refused(web):
    page = web.get("/", Host="evil.example:8377")
    assert page.status == 403 and "This address is not one Swarm serves." in page.html


@pytest.mark.parametrize("headers", [{"Origin": "http://evil.example"}, {"Origin": ""}])
def test_a_post_from_another_origin_is_refused(web, headers):
    assert web.post("/sign-in", headers=headers, token="x").status == 403


def test_an_unknown_path_is_not_found(web):
    assert web.get("/nope").status == 404


def test_an_error_inside_a_handler_is_a_page_and_the_server_keeps_serving(web, monkeypatch):
    monkeypatch.setattr(Swarm, "status", lambda *a, **k: 1 / 0)
    page = web.get("/")
    assert page.status == 500 and "Swarm hit an error: ZeroDivisionError" in page.html
    monkeypatch.undo()
    assert web.get("/").status == 200


def test_a_browser_that_hangs_up_leaves_no_trace_and_the_server_keeps_serving(web, capfd):
    host = web.url.removeprefix("http://")
    address, port = host.rsplit(":", 1)
    with socket.create_connection((address, int(port))) as browser:
        browser.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
        # Closing with no linger resets the connection, so the server's reply cannot be written.
        browser.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    assert web.get("/").status == 200
    # The dropped request is answered on a thread of its own: give it time to print, if it would.
    time.sleep(0.5)
    assert capfd.readouterr().err == ""


def test_with_a_token_every_page_needs_the_sign_in(h):
    with h.web(token="s3cret") as web:
        assert web.get("/").form("/sign-in") == {"token": ""}      # redirected to the sign-in page
        wrong = web.post("/sign-in", token="nope")
        assert wrong.status == 401 and "That is not the token." in wrong.html
        home = web.post("/sign-in", token="s3cret")
        assert home.status == 200 and home.has("projects")
        cookie = web.last_set_cookie
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "s3cret" not in cookie
