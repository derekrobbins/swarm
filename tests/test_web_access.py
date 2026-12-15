"""Who the web UI answers, and how it answers when something is wrong."""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import time

import httpx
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
    with monkeypatch.context() as m:
        m.setattr(Swarm, "status", lambda *a, **k: 1 / 0)
        page = web.get("/")
    assert page.status == 500 and "Swarm hit an error: ZeroDivisionError" in page.html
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
        assert httpx.get(f"http://127.0.0.1:{port}/").status_code == 200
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


def test_with_a_token_poll_needs_the_session(h):
    with h.web(token="s3cret") as web:
        assert web.get("/poll").status == 401


def test_the_sign_in_page_has_no_activity_number(h):
    with h.web(token="s3cret") as web:
        assert "data-seq" not in web.get("/sign-in").html


def test_there_is_no_icon_and_asking_needs_no_session(h):
    with h.web() as web:
        assert web.get("/favicon.ico").status == 204
    with h.web(token="s3cret") as web:
        assert web.get("/favicon.ico").status == 204
