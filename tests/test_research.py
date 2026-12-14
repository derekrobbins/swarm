"""Research findings carry a source and a verbatim quote, which Swarm checks mechanically."""

from __future__ import annotations

import pytest

from harness import LEAF, Harness, question

PAGE = "https://docs.example/widgets"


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


def test_a_research_question_ends_at_research_with_only_checked_findings(h):
    h.script.write({"research": [{
        "tool_calls": [{"name": "fetch_page", "args": {"url": PAGE}}],
        "result": {"questions": [], "findings": [
            _finding("widgets are blue", PAGE, "Widgets are blue"),          # whitespace differs: kept
            _finding("widgets are red", PAGE, "Widgets are red"),            # not in the page
            _finding("from memory", "https://never.fetched/x", "anything"),  # page never fetched
            _finding("the answer", "notes.txt:2", "the answer is 42"),       # in the cited line
            _finding("wrong line", "notes.txt:3", "the answer is 42"),       # not in the cited line
            _finding("missing file", "nope.txt", "x"),
            _finding("escape", "../outside.txt", "x"),
        ]},
    }]})
    item = h.research("What colour are widgets?")
    assert h.item(item)["kind"] == "research_question"
    h.run()

    assert h.path(item) == ["research", "done"]
    hist = h.history(item)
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


def test_research_workers_get_web_tools_through_swarm_and_never_edit_tools(h):
    h.script.write({"research": [{"result": {"questions": [], "findings": []}}]})
    h.research("What colour are widgets?")
    h.run()
    (call,) = [c for c in h.script.calls() if c["context"]["skill"] == "research"]
    assert call["tools"] == ["read_files"]
    assert [t["name"] for t in call["bridged_tools"]] == ["search_web", "fetch_page"]
    assert call["tool_bridge"]["url"].startswith("http://127.0.0.1:")


def test_research_can_raise_questions_that_are_settled_before_work_continues(h):
    h.script.write({
        **LEAF,
        "research": [
            {"result": {"findings": [], "questions": [question("Which API version?", ["v1", "v2"])]}},
            {"result": {"findings": [], "questions": []}},
        ],
        "consequential": [{"result": {"consequential": True, "consequential_reason": "r"}}],
    })
    item = h.propose()
    h.run()
    assert h.path(item) == ["classify", "research", "questions"]
    (q,) = [i for i in h.items() if i["kind"] == "question"]
    h.answer(q["id"], option=1)
    h.run()
    assert h.path(item)[3:6] == ["research", "expand", "grill-arch"]


def test_unknowns_found_during_expansion_send_the_item_back_to_research(h):
    h.script.write({**LEAF, "expand": [
        {"result": {"description": "partial", "unknowns": ["Which widget library?"]}},
        {"result": {"description": "Write hello.txt.", "unknowns": []}},
    ]})
    item = h.propose()
    h.run()
    assert h.path(item)[:6] == ["classify", "research", "expand", "research", "expand", "grill-arch"]
    second_research = h.runs(item, "research")[1]
    assert "Which widget library?" in second_research["inputs"]
