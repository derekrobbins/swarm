from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest
from swarm.testing.http import RecordedServer, Response

HERE = Path(__file__).resolve().parents[1]


def _module(url):
    return load_module(ModuleDir(path=HERE, manifest=read_manifest(HERE), builtin=True), "t", {"url": url})


def test_search_asks_searxng_for_json_and_respects_the_limit():
    results = [{"title": f"t{i}", "url": f"https://x/{i}", "content": "c"} for i in range(5)]
    server = RecordedServer({("GET", "/search"): Response(200, {"results": results})})
    out = _module(server.url).search("widgets", 2)
    assert [r["url"] for r in out] == ["https://x/0", "https://x/1"]
    assert server.requests[0].query == {"q": ["widgets"], "format": ["json"]}


def test_pages_are_fetched_as_text_without_scripts_or_styles():
    html = "<html><head><style>p{}</style></head><body><h1>Title</h1><p>Widgets  are\n blue.</p><script>no()</script></body></html>"
    server = RecordedServer({("GET", "/p"): Response(200, html, {"Content-Type": "text/html"})})
    page = _module(server.url).fetch(server.url + "/p")
    assert page["content"] == "Title\nWidgets are blue."


def test_plain_text_pages_are_kept_as_they_are():
    server = RecordedServer({("GET", "/t"): Response(200, "a  b\nc", {"Content-Type": "text/plain"})})
    assert _module(server.url).fetch(server.url + "/t")["content"] == "a  b\nc"
