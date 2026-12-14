"""Questions raised by grilling become items, settled by blind answers where safe and
otherwise by the operator, all through the default machine's configuration."""

from __future__ import annotations

import pytest

from driver import LEAF, Driver, question


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.occupy_first_ids()  # so item ids differ from item numbers
    h.new()
    return h


def _grill_arch_asks(h: Driver, q: dict) -> None:
    h.script.write({**LEAF, "grill-arch": [{"result": {"questions": [q]}}, {"result": {"questions": []}}]})


def _questions(h: Driver) -> list[dict]:
    return [i for i in h.items() if i["kind"] == "question"]


def _judged(h: Driver, consequential: bool) -> None:
    h.script.add("consequential", {"result": {"consequential": consequential, "consequential_reason": "because"}})


def test_an_inconsequential_question_settles_when_the_blind_answer_matches_the_recommendation(h):
    _grill_arch_asks(h, question("Which file format?", ["plain text", "json"], recommended=0))
    _judged(h, False)
    h.script.add("blind-answer", {"result": {"blind_answer": "Plain text fits the repository."}})
    h.script.add("match-answer", {"result": {"matched": 0}})
    item = h.propose()
    h.run()

    path = h.path(item)
    assert path[:5] == ["classify", "expand", "grill-arch", "questions", "grill-arch"]
    assert path[-1] == "merge"
    (q,) = _questions(h)
    assert q["parent_number"] == item and q["request"] == "Which file format?"
    assert h.path(q["number"]) == ["judge", "blind-answer", "match", "agreed", "answered"]
    facts = h.history(q["number"])["facts"]
    assert facts["answer"] == "plain text" and facts["matched"] == "plain text"


def test_the_blind_worker_sees_neither_options_nor_recommendation_and_the_matcher_not_the_recommendation(h):
    _grill_arch_asks(h, question("Which file format?", ["plain-text-format", "json-format"], recommended=1))
    _judged(h, False)
    h.script.add("blind-answer", {"result": {"blind_answer": "Use json."}})
    h.script.add("match-answer", {"result": {"matched": 1}})
    h.propose()
    h.run()
    (q,) = _questions(h)
    (blind,) = h.runs(q["number"], "blind-answer")
    assert "Which file format?" in blind["inputs"]
    assert "plain-text-format" not in blind["inputs"] and "json-format" not in blind["inputs"]
    (match,) = h.runs(q["number"], "match-answer")
    assert "plain-text-format" in match["inputs"] and "Use json." in match["inputs"]
    assert "recommended" not in match["inputs"]


def test_a_consequential_question_waits_for_the_operator_without_a_blind_answer(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"], recommended=0))
    _judged(h, True)
    item = h.propose()
    h.run()

    assert h.item(item)["state"] == "questions"
    (q,) = _questions(h)
    assert q["state"] == "ask-operator"
    assert h.runs(q["number"], "blind-answer") == []
    awaiting = q["awaiting"]
    assert awaiting["command"] == "answer"
    assert awaiting["choices"] == ["sqlite", "postgres"]
    assert awaiting["shows"]["recommended"] == "sqlite"
    assert awaiting["shows"]["tradeoffs"] == "some"
    out = h.cli("status")
    assert "waiting for you: Which database?" in out and "1. sqlite" in out


def test_the_operators_answer_returns_the_item_to_the_state_that_raised_the_question(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    _judged(h, True)
    item = h.propose()
    h.run()
    (q,) = _questions(h)

    assert "Set answer on item" in h.answer(q["number"], option=2)
    h.run()
    assert h.item(q["number"])["state"] == "answered"
    assert h.history(q["number"])["facts"]["answer"] == "postgres"
    assert h.path(item)[3:5] == ["questions", "grill-arch"]
    assert h.item(item)["state"] == "merge"
    # The rerun of grill-arch was shown the answer.
    second = h.runs(item, "grill-arch")[-1]
    assert "postgres" in second["inputs"]


def test_the_operator_may_answer_in_their_own_words(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    _judged(h, True)
    h.propose()
    h.run()
    (q,) = _questions(h)
    h.answer(q["number"], text="duckdb")
    assert h.history(q["number"])["facts"]["answer"] == "duckdb"


def test_a_dissenting_blind_answer_sends_the_question_to_the_operator_and_is_shown(h):
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"], recommended=0))
    _judged(h, False)
    h.script.add("blind-answer", {"result": {"blind_answer": "The code uses spaces."}})
    h.script.add("match-answer", {"result": {"matched": 1}})
    h.propose()
    h.run()
    (q,) = _questions(h)
    assert q["state"] == "ask-operator"
    assert q["awaiting"]["shows"]["blind_answer"] == "The code uses spaces."
    assert q["awaiting"]["shows"]["matched"] == "spaces"
    assert "blind_answer: The code uses spaces." in h.cli("status")


def test_an_answer_matching_no_option_counts_as_dissent(h):
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"]))
    _judged(h, False)
    h.script.add("blind-answer", {"result": {"blind_answer": "Whatever the formatter does."}})
    h.script.add("match-answer", {"result": {"matched": None}})
    h.propose()
    h.run()
    (q,) = _questions(h)
    assert q["state"] == "ask-operator"


def test_more_blind_answers_are_more_states_and_every_one_must_agree(h):
    h.write_project_config({"verification": "true"})
    h.write_project_machine({
        "facts": {
            "blind_answer_2": {"type": "text", "description": "Your answer."},
            "matched_2": {"type": "option", "choices": "options"},
        },
        "states": {
            "match": {"next": ["blind-answer-2", "ask-operator"]},
            "blind-answer-2": {
                "skill": "blind-answer", "reads": ["request"], "writes": ["blind_answer_2"],
                "next": ["match-2"], "requires": [{"facts_equal": ["matched", "recommended"]}],
            },
            "match-2": {
                "skill": "match-answer", "reads": ["request", "options", "blind_answer_2"], "writes": ["matched_2"],
                "next": ["agreed", "ask-operator"], "requires": [{"has_fact": "blind_answer_2"}],
            },
            "agreed": {"requires": [{"facts_equal": ["matched", "recommended"]}, {"facts_equal": ["matched_2", "recommended"]}]},
        },
    })
    _grill_arch_asks(h, question("Tabs or spaces?", ["tabs", "spaces"]))
    _judged(h, False)
    h.script.add("blind-answer", {"result": {"blind_answer": "tabs"}}, {"result": {"blind_answer_2": "spaces"}})
    h.script.add("match-answer", {"result": {"matched": 0}}, {"result": {"matched_2": 1}})
    h.propose()
    h.run()
    (q,) = _questions(h)
    assert h.path(q["number"]) == ["judge", "blind-answer", "match", "blind-answer-2", "match-2", "ask-operator"]


def test_answers_are_validated(h):
    _grill_arch_asks(h, question("Which database?", ["sqlite", "postgres"]))
    _judged(h, True)
    item = h.propose()
    h.run()
    (q,) = _questions(h)
    assert "choose an option from 1 to 2" in h.cli("answer", h.ref(q["number"]), "--option", "3", expect=1)
    assert "not waiting for 'answer'" in h.cli("answer", h.ref(item), "--option", "1", expect=1)
    h.answer(q["number"], option=1)
    h.run()
    assert "not waiting for 'answer'" in h.cli("answer", h.ref(q["number"]), "--option", "1", expect=1)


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
    assert _questions(h) == []
