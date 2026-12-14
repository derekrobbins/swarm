"""Questions raised by grilling, settled by blind answers where safe, and otherwise by the operator."""

from __future__ import annotations

import json

import pytest

from harness import LEAF, Harness, question


@pytest.fixture
def h(tmp_path, monkeypatch) -> Harness:
    h = Harness(tmp_path, monkeypatch)
    h.new()
    return h


def _grill_arch_asks(h: Harness, q: dict) -> None:
    h.script.write({**LEAF, "grill-arch": [{"result": {"questions": [q]}}, {"result": {"questions": []}}]})


def test_an_inconsequential_question_settles_when_the_blind_answer_matches_the_recommendation(h):
    _grill_arch_asks(h, question("Which file format?", ["plain text", "json"], recommended=0))
    h.script.add("consequential", {"result": {"consequential": False, "reason": "easy to change"}})
    h.script.add("blind-answer", {"result": {"answer": "Plain text fits the repo."}})
    h.script.add("match-answer", {"result": {"option": 0}})
    item = h.propose()
    h.run()

    path = h.path(item)
    assert path[:6] == ["classify", "research", "expand", "grill-arch", "resolve", "grill-arch"]
    assert path[-1] == "merge"
    (q,) = h.history(item)["questions"]
    assert q["status"] == "settled" and q["answered_by"] == "resolution" and q["answer"] == "plain text"


def test_the_blind_worker_sees_neither_options_nor_recommendation_and_the_matcher_not_the_recommendation(h):
    _grill_arch_asks(h, question("Which file format?", ["plain-text-format", "json-format"], recommended=1))
    h.script.add("consequential", {"result": {"consequential": False, "reason": "r"}})
    h.script.add("blind-answer", {"result": {"answer": "Use json."}})
    h.script.add("match-answer", {"result": {"option": 1}})
    item = h.propose()
    h.run()
    (blind,) = h.runs(item, "blind-answer")
    assert "Which file format?" in blind["inputs"]
    assert "plain-text-format" not in blind["inputs"] and "json-format" not in blind["inputs"]
    (match,) = h.runs(item, "match-answer")
    assert "plain-text-format" in match["inputs"] and "Use json." in match["inputs"]
    assert "recommended" not in match["inputs"]


def test_a_consequential_question_goes_to_the_operator_without_a_blind_answer(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"], recommended=0))
    h.script.add("consequential", {"result": {"consequential": True, "reason": "hard to reverse"}})
    item = h.propose()
    h.run()

    assert h.item(item)["state"] == "human"
    assert h.runs(item, "blind-answer") == []
    (waiting,) = h.item(item)["questions"]
    assert waiting["question"] == "Which database?"
    assert waiting["options"] == ["sqlite", "postgres"]
    assert waiting["recommended"] == 1
    assert waiting["tradeoffs"] == "some"
    assert "Which database?" in h.cli("status")


def test_the_operators_answer_returns_the_item_to_the_state_that_raised_the_question(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    h.script.add("consequential", {"result": {"consequential": True, "reason": "r"}})
    item = h.propose()
    h.run()
    (waiting,) = h.item(item)["questions"]

    out = h.answer(waiting["id"], option=2)
    assert "moved to grill-arch" in out
    h.run()
    assert h.item(item)["state"] == "merge"
    (q,) = h.history(item)["questions"]
    assert q["answer"] == "postgres" and q["answered_by"] == "operator"
    # The rerun of grill-arch was shown the answer.
    second = h.runs(item, "grill-arch")[-1]
    assert "postgres" in second["inputs"]


def test_the_operator_may_answer_in_their_own_words(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    h.script.add("consequential", {"result": {"consequential": True, "reason": "r"}})
    item = h.propose()
    h.run()
    (waiting,) = h.item(item)["questions"]
    h.answer(waiting["id"], text="duckdb")
    (q,) = h.history(item)["questions"]
    assert q["answer"] == "duckdb" and q["answer_option"] is None


def test_a_dissenting_blind_answer_sends_the_question_to_the_operator_and_is_shown(h):
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"], recommended=0))
    h.script.add("consequential", {"result": {"consequential": False, "reason": "r"}})
    h.script.add("blind-answer", {"result": {"answer": "The code uses spaces."}})
    h.script.add("match-answer", {"result": {"option": 1}})
    item = h.propose()
    h.run()
    assert h.item(item)["state"] == "human"
    (waiting,) = h.item(item)["questions"]
    assert waiting["dissent"] == [{"answer": "The code uses spaces.", "option": 1}]
    assert "a blind answer disagreed (option 2): The code uses spaces." in h.cli("status")


def test_an_answer_matching_no_option_counts_as_dissent(h):
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"]))
    h.script.add("consequential", {"result": {"consequential": False, "reason": "r"}})
    h.script.add("blind-answer", {"result": {"answer": "Whatever the formatter does."}})
    h.script.add("match-answer", {"result": {"option": None}})
    item = h.propose()
    h.run()
    assert h.item(item)["state"] == "human"


def test_every_blind_answer_must_agree_when_more_are_configured(h):
    h.write_central(resolution={"blind_answers": 2})
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"]))
    h.script.add("consequential", {"result": {"consequential": False, "reason": "r"}})
    h.script.add("blind-answer", {"result": {"answer": "tabs"}}, {"result": {"answer": "spaces"}})
    h.script.add("match-answer", {"result": {"option": 0}}, {"result": {"option": 1}})
    item = h.propose()
    h.run()
    assert len(h.runs(item, "blind-answer")) == 2
    assert h.item(item)["state"] == "human"
    (waiting,) = h.item(item)["questions"]
    assert waiting["dissent"] == [{"answer": "spaces", "option": 1}]


def test_answers_are_validated(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    h.script.add("consequential", {"result": {"consequential": True, "reason": "r"}})
    item = h.propose()
    h.run()
    (waiting,) = h.item(item)["questions"]
    assert "choose an option from 1 to 2" in h.cli("answer", str(waiting["id"]), "--option", "3", expect=1)
    h.answer(waiting["id"], option=1)
    assert "already settled" in h.cli("answer", str(waiting["id"]), "--option", "1", expect=1)


def test_a_question_with_an_out_of_range_recommendation_is_an_invalid_result(h):
    bad = question("Which?", ["a", "b"], recommended=5)
    h.script.write({**LEAF, "grill-arch": [{"result": {"questions": [bad]}}, {"result": {"questions": []}}]})
    item = h.propose()
    h.run()
    runs = h.runs(item, "grill-arch")
    assert runs[0]["outcome"] == "invalid" and "recommended" in runs[0]["error"]
    assert runs[1]["outcome"] == "ok"
    # The retry was told what was wrong.
    calls = [c for c in h.script.calls() if c["context"]["skill"] == "grill-arch"]
    assert calls[0]["feedback"] is None and "recommended" in calls[1]["feedback"]
    assert json.dumps(h.history(item)["questions"]) == "[]"
