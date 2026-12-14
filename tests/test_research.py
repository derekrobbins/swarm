"""Expansion plans research; each research request becomes a research item from the codebase
or the web, whose findings carry a source and a verbatim quote that Swarm checks (ADR 0006, 0011)."""

from __future__ import annotations

import pytest

from harness import LEAF, Harness, question

PAGE = "https://docs.example/widgets"
TOO_LARGE = {"result": {"spec": "Two files.", "small_enough": False, "size_reason": "two concerns"}}


@pytest.fixture
def h(tmp_path, monkeypatch) -> Harness:
    h = Harness(tmp_path, monkeypatch)
    h.write_central(profiles={"fake-web-search": {"default": {"pages": {PAGE: "Widgets  are\nblue on Tuesdays."}}}})
    folder = h.new()
    (folder / "notes.txt").write_text("line one\nthe answer is 42\nline three\n")
    h.git("add", "-A")
    h.git("commit", "-m", "notes")
    return h


def _finding(claim: str, source: str, quote: str) -> dict:
    return {"claim": claim, "source": source, "quote": quote}


def _request(title: str, description: str, source: str) -> dict:
    return {"title": title, "description": description, "source": source}


def _expand(description: str = "Write hello.txt.", *requests: dict) -> dict:
    return {"result": {"description": description, "research_requests": list(requests)}}


WEB = _request("What widgets are", "Their colour, from the docs", "web")
CODE = _request("Existing notes", "What notes.txt says", "codebase")
FETCH = [{"name": "fetch_page", "args": {"url": PAGE}}]
NOTHING_FOUND = {"result": {"questions": [], "findings": []}}


def _research_children(h: Harness, item: int) -> list[dict]:
    return [i for i in h.items() if i["parent_id"] == item and i["kind"] == "research_question"]


def test_expansion_requests_research_and_each_request_becomes_a_research_item(h):
    h.script.write({**LEAF,
        "expand": [_expand("", WEB, CODE), _expand()],
        "research-web": [{"tool_calls": FETCH, "result": {"questions": [], "findings": [
            _finding("widgets are blue", PAGE, "Widgets are blue")]}}],
        "research-code": [{"result": {"questions": [], "findings": [
            _finding("the answer", "notes.txt:2", "the answer is 42")]}}]})
    item = h.propose()
    h.run()

    assert h.path(item)[:5] == ["classify", "expand", "researching", "expand", "grill-arch"]
    web, code = _research_children(h, item)
    assert (web["title"], web["request"]) == ("What widgets are", "Their colour, from the docs")
    assert h.path(web["id"]) == ["queued", "research-web", "done"]
    assert h.path(code["id"]) == ["queued", "research-code", "done"]
    assert h.history(item)["facts"].get("findings") is None  # findings live on the research items
    second = h.runs(item, "expand")[1]["inputs"]
    assert "widgets are blue" in second and "the answer" in second
    assert "the answer" in h.runs(item, "grill-arch")[0]["inputs"]


def test_research_workers_get_only_their_own_sources_tools(h):
    h.script.write({**LEAF, "expand": [_expand("", WEB, CODE), _expand()],
                    "research-web": [NOTHING_FOUND], "research-code": [NOTHING_FOUND]})
    h.propose()
    h.run()
    calls = {c["context"]["skill"]: c for c in h.script.calls()}
    assert calls["research-code"]["tools"] == ["read_files"]
    assert not calls["research-code"].get("bridged_tools")
    assert not calls["research-web"]["tools"]
    assert [t["name"] for t in calls["research-web"]["bridged_tools"]] == ["search_web", "fetch_page"]
    assert calls["research-web"]["tool_bridge"]["url"].startswith("http://127.0.0.1:")
    assert calls["expand"].get("tools") is None  # a direct model call


def test_only_checked_findings_are_kept_on_a_research_item(h):
    h.script.write({**LEAF, "expand": [_expand("", WEB), _expand()],
        "research-web": [{"tool_calls": FETCH, "result": {"questions": [], "findings": [
            _finding("widgets are blue", PAGE, "Widgets are blue"),          # whitespace differs: kept
            _finding("widgets are red", PAGE, "Widgets are red"),            # not in the page
            _finding("from memory", "https://never.fetched/x", "anything"),  # page never fetched
            _finding("the answer", "notes.txt:2", "the answer is 42"),       # in the cited line
            _finding("wrong line", "notes.txt:3", "the answer is 42"),       # not in the cited line
            _finding("missing file", "nope.txt", "x"),
            _finding("escape", "../outside.txt", "x"),
        ]}}]})
    item = h.propose()
    h.run()
    (web,) = _research_children(h, item)
    hist = h.history(web["id"])
    kept = [f["claim"] for f in hist["findings"] if f["kept"]]
    assert kept == ["widgets are blue", "the answer"]
    reasons = {f["claim"]: f["reason"] for f in hist["findings"] if not f["kept"]}
    assert reasons == {
        "widgets are red": "quote not found in the fetched page",
        "from memory": "the page was not fetched during this item's research",
        "wrong line": "quote not found in lines 3-3",
        "missing file": "the file does not exist",
        "escape": "the file is outside the repository",
    }
    assert [f["claim"] for f in hist["facts"]["findings"]] == kept


def test_a_research_question_plans_its_own_research_and_is_done_when_expansion_needs_no_more(h):
    h.script.write({"expand": [_expand("", WEB), _expand("Widgets are blue.")],
                    "research-web": [{"tool_calls": FETCH, "result": {"questions": [], "findings": [
                        _finding("widgets are blue", PAGE, "Widgets are blue")]}}]})
    item = h.research("What colour are widgets?")
    assert h.item(item)["kind"] == "research_question"
    h.run()
    assert h.path(item) == ["expand", "researching", "expand", "done"]


def test_a_decomposed_child_is_shown_its_ancestors_findings(h):
    h.script.write({**LEAF,
        "expand": [_expand("", WEB), _expand("Two files.")],
        "research-web": [{"tool_calls": FETCH, "result": {"questions": [], "findings": [
            _finding("widgets are blue", PAGE, "Widgets are blue")]}}],
        "spec": [TOO_LARGE, LEAF["spec"][0]],
        "decompose": [{"result": {"children": [{"title": "Write a", "description": "Create a.txt", "blockers": []}]}}]})
    item = h.propose()
    h.run()
    (child,) = [i for i in h.items() if i["parent_id"] == item and i["kind"] == "feature"]
    assert "widgets are blue" in h.runs(child["id"], "expand")[0]["inputs"]
