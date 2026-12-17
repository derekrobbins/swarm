"""The web UI serves a static export: each page allows its own inline scripts by hash, and no path leaves the export."""

from __future__ import annotations

import base64
import hashlib
import http.client
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

import pytest

from driver import Driver

PASS = f'"{sys.executable}" -c "pass"'
PLAIN = "default-src 'self'; frame-ancestors 'none'"
REAL_EXPORT = Path(__file__).resolve().parents[1] / "src/swarm/web/static"


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


@pytest.fixture
def export(tmp_path):
    root = tmp_path / "out"
    (root / "_next/static/chunks").mkdir(parents=True)
    page = '<html><body><script>a()</script><script src="/_next/x.js"></script></body></html>'
    (root / "index.html").write_text(page)
    (root / "project.html").write_text("<html><body>project</body></html>")
    (root / "404.html").write_text("<html><body><!-- 404 --></body></html>")
    (root / "_next/static/chunks/x.js").write_text("x()")
    (root / "project.txt").write_text("rsc")
    (tmp_path / "secret.txt").write_text("secret")
    (root / "leak.txt").symlink_to(tmp_path / "secret.txt")
    return root


@pytest.fixture
def web(h, export):
    with h.web(static_root=export) as web:
        yield web


def test_the_root_and_a_page_name_serve_their_exported_html(web):
    for path, text in [("/", "a()"), ("/project?name=a", "project")]:
        r = web.raw(path)
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html") and text in r.text


def test_an_html_page_allows_exactly_its_inline_scripts_by_hash(web):
    csp = web.raw("/").headers["content-security-policy"]
    expected = "'sha256-" + base64.b64encode(hashlib.sha256(b"a()").digest()).decode() + "'"
    assert f"script-src 'self' {expected};" in csp
    assert csp.startswith("default-src 'self'") and "frame-ancestors 'none'" in csp


def test_a_burst_of_connections_is_all_served(web):
    # A browser opening a page asks for its scripts at once, over several new connections;
    # a short listen queue would refuse some of them with a reset and the page would not boot.
    # This reproduces the reset on macOS; on Linux a full accept queue drops the SYN and the
    # client retries, so there it passes, only more slowly.
    host, port = web.url.removeprefix("http://").rsplit(":", 1)
    start = threading.Barrier(48)

    def fetch(_):
        start.wait()
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        try:
            conn.request("GET", "/_next/static/chunks/x.js")
            return conn.getresponse().status
        except OSError as e:
            return type(e).__name__
        finally:
            conn.close()

    with ThreadPoolExecutor(48) as pool:
        got = list(pool.map(fetch, range(48)))
    assert got == [200] * 48


def test_other_files_keep_the_plain_policy(web):
    assert web.raw("/_next/static/chunks/x.js").headers["content-security-policy"] == PLAIN


def test_an_rsc_payload_is_served_as_text(web):
    r = web.raw("/project.txt?_rsc=1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize("path", [
    "/_next/%2e%2e/%2e%2e/x", "/nope", "/project.html/x", "/%2e%2e/secret.txt",
])
def test_paths_outside_the_export_or_absent_are_the_exported_404(web, path):
    r = web.raw(path)
    assert r.status_code == 404 and "<!-- 404 -->" in r.text


def test_a_symlink_out_of_the_export_is_not_followed(web):
    r = web.raw("/leak.txt")
    assert r.status_code == 404 and "secret" not in r.text


def test_without_a_build_every_page_says_to_run_install(h, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with h.web(static_root=empty) as web:
        for path in ["/", "/project"]:
            r = web.raw(path)
            assert r.status_code == 503
            assert "The web UI is not built. Run ./install.sh from the Swarm checkout." in r.text


def test_the_export_needs_no_session(h, export):
    with h.web(token="s3cret", static_root=export) as web:
        assert web.raw("/").status_code == 200


@pytest.mark.parametrize("target", ["/_next/../index.html", "/_next/../../secret.txt", "/_next//x.js", "/./index.html"])
def test_a_request_line_with_dot_or_empty_segments_is_the_exported_404(web, target):
    status, body = web.sent(target)
    assert status == 404 and "<!-- 404 -->" in body


def test_a_changed_page_is_hashed_again(export):
    from swarm.web.static_files import Export

    page = export / "index.html"
    before = Export(export).script_hashes(page)
    cached = Export(export)
    cached.script_hashes(page)
    page.write_text("<script>b()</script>")  # same mtime tick is possible, but the size differs
    assert cached.script_hashes(page) != before


class _InlineScripts(HTMLParser):
    """Every inline script in a page, whatever its type, as (type, text); and any inline style,
    which the policy refuses."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[tuple[str, str]] = []
        self.styles: list[str] = []
        self._open: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        names = dict(attrs)
        if tag == "style" or "style" in names:
            self.styles.append(tag)
        if tag == "script" and "src" not in names:
            self._open = ((names.get("type") or "").lower(), [])

    def handle_data(self, data):
        if self._open is not None:
            self._open[1].append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._open is not None:
            self.found.append((self._open[0], "".join(self._open[1])))
            self._open = None


@pytest.mark.skipif(not (REAL_EXPORT / "index.html").is_file(), reason="the web UI is not built (run npm run build in web/)")
def test_the_real_export_boots_under_its_policy(h):
    with h.web(static_root=REAL_EXPORT) as web:
        r = web.raw("/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    parser = _InlineScripts()
    parser.feed(r.text)
    assert parser.found, "an exported page has inline scripts to boot"
    for kind, text in parser.found:
        assert kind in ("", "text/javascript", "module"), f"the server does not hash an inline script of type {kind!r}"
        digest = "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
        assert digest in csp
    assert parser.styles == []


# Code in a dependency that adds a <style> element at run time, which the policy refuses (it
# allows no inline style). web/scripts/no-inserted-css.cjs takes each out at build time, and
# globals.css loads the rules as a file instead. Each marker is text only that code has, so a
# dependency upgrade or a bundler change that brings the injection back fails here.
STYLE_INJECTIONS = {
    "sonner's stylesheet": "--toast-icon-margin-start",
    "react-style-singleton's <style> element (the scroll lock of sheets, menus and dialogs)": "styleSheet.cssText",
}


@pytest.mark.skipif(not (REAL_EXPORT / "index.html").is_file(), reason="the web UI is not built (run npm run build in web/)")
@pytest.mark.parametrize("what", STYLE_INJECTIONS)
def test_no_exported_script_adds_a_style_element(what):
    chunks = sorted((REAL_EXPORT / "_next").rglob("*.js"))
    assert chunks, "the export has scripts"
    marker = STYLE_INJECTIONS[what]
    found = [c.relative_to(REAL_EXPORT).as_posix() for c in chunks if marker in c.read_text(encoding="utf-8")]
    assert found == [], f"{what} is in {found}"


def test_head_of_a_page_has_the_get_status_and_headers_and_no_body(web):
    got, head = web.raw("/"), web.head("/")
    assert head.status_code == 200 and head.content == b""
    for name in ("content-security-policy", "content-type", "content-length", "x-frame-options", "cache-control"):
        assert head.headers[name] == got.headers[name]


def test_head_of_a_missing_file_is_not_found(web):
    head = web.head("/nope")
    assert head.status_code == 404 and head.content == b""
