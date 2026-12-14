"""Fact types: what a worker must return for each, and how each value is recorded."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

import bench as bench_module
from bench import MACHINE, Bench
from swarm.errors import ConfigError, SwarmError
from swarm.facts import Piece, Recording, build_schema, check_result, create_children, fact_type, record_result
from swarm.items import ItemContext

FACTS: dict[str, Any] = {
    "kind": {"type": "kind"},
    "impact": {"type": "impact"},
    "title": {"type": "title"},
    "notes": {"type": "text"},
    "findings": {"type": "findings"},
    "options": {"type": "text_list"},
    "recommended": {"type": "text"},
    "tradeoffs": {"type": "text"},
    "matched": {"type": "option", "choices": "options"},
    "related": {"type": "items"},
    "drafts": {"type": "files"},
    "source": {"type": "one_of", "values": ["codebase", "web"]},
    "requests": {"type": "pieces", "carries": ["source"]},
    "questions": {
        "type": "questions",
        "creates": {"state": "start", "kind": "question",
                    "parts": {"options": "options", "recommended": "recommended", "tradeoffs": "tradeoffs"}},
    },
    "children": {
        "type": "children",
        "creates": {"state": "start", "files_first": {
            "fact": "drafts", "title": "Record the drafts", "state": "middle", "facts": {"notes": "already written"}}},
    },
}


def machine(**facts: Any) -> dict[str, Any]:
    return {**MACHINE, "facts": {**MACHINE["facts"], **FACTS, **facts}}


@pytest.fixture
def bench(tmp_path) -> Bench:
    return Bench(tmp_path, machine())


def record(bench: Bench, item: int, values: dict[str, Any], working_copy=None) -> str | None:
    """Validate and record a result as the engine would. Returns the feedback instead if the result is refused."""
    config, writes = bench.project.config, list(values)
    result = build_schema("test", {n: config.facts[n] for n in writes}, config.kinds, config.facts).model_validate(values)
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items, working_copy=working_copy)
    problem = check_result(recording, writes, result)
    if problem is None:
        record_result(recording, writes, result)
    return problem


def test_a_plain_fact_is_recorded_as_it_was_returned(bench):
    item = bench.create()
    record(bench, item, {"notes": "all good", "options": ["a", "b"]})
    assert bench.db.facts(item) == {"notes": "all good", "options": ["a", "b"]}


def test_kind_title_and_impact_describe_the_item_itself(bench):
    item = bench.create()
    record(bench, item, {"kind": "feature", "title": "Add a greeting", "impact": 4})
    row = bench.row(item)
    assert (row["kind"], row["title"], row["impact"]) == ("feature", "Add a greeting", 4)
    assert bench.db.facts(item) == {}


def test_a_kind_outside_the_configured_kinds_is_refused(bench):
    with pytest.raises(ValidationError):
        record(bench, bench.create(), {"kind": "epic"})


def test_the_operators_impact_stands_and_the_workers_is_still_recorded(bench):
    item = bench.create()
    bench.items.override_impact(item, 5)
    record(bench, item, {"impact": 2})
    assert bench.row(item)["impact_override"] == 5 and bench.row(item)["impact"] is None
    assert bench.db.facts(item)["impact"] == 2


def test_only_findings_whose_quote_is_in_the_source_are_kept(bench, tmp_path):
    wc = tmp_path / "wc"
    wc.mkdir()
    (wc / "README.md").write_text("The answer is 42.\n", encoding="utf-8")
    item = bench.create()
    record(bench, item, {"findings": [
        {"claim": "the answer is known", "source": "README.md", "quote": "The answer is 42."},
        {"claim": "the answer is 43", "source": "README.md", "quote": "The answer is 43."},
    ]}, working_copy=wc)
    assert [f["claim"] for f in bench.db.facts(item)["findings"]] == ["the answer is known"]
    assert [(f["claim"], bool(f["kept"])) for f in bench.db.findings(item, kept_only=False)] == [
        ("the answer is known", True), ("the answer is 43", False)]


def test_each_question_becomes_a_child_item_holding_its_parts(bench):
    item = bench.create()
    bench.items.describe(item, kind="feature", impact=4)
    record(bench, item, {"questions": [
        {"question": "Which colour?", "options": ["red", "blue"], "recommended": 1, "tradeoffs": "taste"}]})
    (question,) = bench.db.children(item)
    assert (question["request"], question["state"], question["kind"], question["via"]) == ("Which colour?", "start", "question", "questions")
    assert question["impact"] == 4 and question["depth"] == 1
    assert bench.db.facts(question["id"]) == {"options": ["red", "blue"], "recommended": "blue", "tradeoffs": "taste"}
    assert ItemContext(bench.db, bench.project, question["id"]).is_question()


def test_children_are_created_with_blockers_on_the_earlier_pieces_they_name(bench):
    item = bench.create()
    bench.items.describe(item, kind="feature")
    record(bench, item, {"children": [
        {"title": "a", "description": "do a", "blockers": []},
        {"title": "b", "description": "do b", "blockers": [0]},
    ]})
    a, b = bench.db.children(item)
    assert (a["title"], a["request"], a["kind"], a["state"]) == ("a", "do a", "feature", "start")
    assert [x["id"] for x in bench.db.blockers(b["id"])] == [a["id"]]
    assert bench.db.blockers(a["id"]) == []
    assert not ItemContext(bench.db, bench.project, a["id"]).is_question()


def test_a_child_may_only_be_blocked_by_an_earlier_child(bench):
    with pytest.raises(ValidationError, match="earlier children"):
        record(bench, bench.create(), {"children": [{"title": "a", "description": "do a", "blockers": [1]},
                                                    {"title": "b", "description": "do b", "blockers": []}]})


def test_drafted_files_go_first_in_a_child_of_their_own_that_blocks_the_others(bench):
    item = bench.create()
    record(bench, item, {"drafts": [{"path": "GLOSSARY.md", "content": "# Terms\n"}]})
    record(bench, item, {"children": [{"title": "a", "description": "do a", "blockers": []}]})
    first, a = bench.db.children(item)
    assert (first["title"], first["state"]) == ("Record the drafts", "middle")
    assert bench.db.facts(first["id"]) == {"drafts": [{"path": "GLOSSARY.md", "content": "# Terms\n"}], "notes": "already written"}
    assert [x["id"] for x in bench.db.blockers(a["id"])] == [first["id"]]
    assert "drafts" not in bench.db.facts(item)


def test_a_drafted_file_must_stay_inside_the_repository(bench):
    with pytest.raises(ValidationError, match="relative to the repository root"):
        record(bench, bench.create(), {"drafts": [{"path": "../outside.md", "content": "x"}]})


def test_decomposition_stops_at_the_depth_limit(tmp_path):
    from swarm.errors import Stall

    bench = Bench(tmp_path, {**machine(), "limits": {"depth_limit": 0}})
    with pytest.raises(Stall, match="depth limit"):
        record(bench, bench.create(), {"children": [{"title": "a", "description": "do a", "blockers": []}]})


def test_an_action_can_create_children_through_a_children_fact(bench):
    item = bench.create()
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items)
    create_children(recording, "children", [Piece(None, "fix the first place"), Piece(None, "fix the second")], kind="question")
    assert [(c["request"], c["kind"], c["via"]) for c in bench.db.children(item)] == [
        ("fix the first place", "question", "children"), ("fix the second", "question", "children")]


def test_a_one_of_fact_accepts_only_its_values(bench):
    item = bench.create()
    assert record(bench, item, {"source": "web"}) is None
    assert bench.db.facts(item)["source"] == "web"
    with pytest.raises(ValidationError):
        record(bench, item, {"source": "memory"})


def test_pieces_are_recorded_as_plain_data_with_the_facts_they_carry(bench):
    item = bench.create()
    record(bench, item, {"requests": [{"title": "t", "description": "d", "source": "codebase"}]})
    assert bench.db.facts(item)["requests"] == [{"title": "t", "description": "d", "source": "codebase"}]
    with pytest.raises(ValidationError):
        record(bench, item, {"requests": [{"title": "t", "description": "d", "source": "memory"}]})
    with pytest.raises(ValidationError):
        record(bench, item, {"requests": [{"title": "t", "description": "d"}]})


def test_children_carry_the_facts_their_piece_names(bench):
    item = bench.create()
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items)
    create_children(recording, "children", [Piece("Tetris", "what Tetris is", facts={"source": "web"})])
    (child,) = bench.db.children(item)
    assert (child["title"], child["request"]) == ("Tetris", "what Tetris is")
    assert bench.db.facts(child["id"])["source"] == "web"


def test_children_of_a_fact_that_is_not_depth_limited_ignore_the_depth_limit(tmp_path):
    research = {"type": "children", "creates": {"state": "start", "depth_limited": False}}
    bench = Bench(tmp_path, {**machine(research=research), "limits": {"depth_limit": 0}})
    item = bench.create()
    recording = Recording(ItemContext(bench.db, bench.project, item), bench.items)
    create_children(recording, "research", [Piece("a", "do a")])
    assert len(bench.db.children(item)) == 1


def test_the_default_depth_limit_is_five():
    from swarm.config import Limits

    assert Limits().depth_limit == 5
    assert bench_module.config({}).limits.depth_limit == 5


@pytest.mark.parametrize("source, ok", [("requests", True), ("options", True), ("notes", False)])
def test_children_are_created_from_a_text_list_or_a_pieces_fact(source, ok):
    states = {"start": {"steps": [{"action": "create_children", "with": {"from": source, "via": "children"}}],
                        "next": ["start"], "requires": ["has_kind"]}}
    if ok:
        bench_module.config({**machine(), "states": {**MACHINE["states"], **states}})
    else:
        with pytest.raises(ConfigError, match="from must name a fact of type text_list or pieces"):
            bench_module.config({**machine(), "states": {**MACHINE["states"], **states}})


def test_a_result_naming_items_may_only_name_other_items_of_the_project_outside_its_own_tree(bench):
    item = bench.create()
    child = bench.create("child", parent=bench.row(item))
    other = bench.create("other")
    problem = record(bench, child, {"related": [other, item, 99]})
    assert problem is not None
    assert f"related: item {item} is part of this item's own work" in problem
    assert "related: there is no item 99 in this project" in problem
    assert "related" not in bench.db.facts(child)

    assert record(bench, child, {"related": [other]}) is None
    assert bench.db.facts(child)["related"] == [other]


def test_an_option_is_recorded_as_the_entry_it_chose(bench):
    item = bench.create()
    record(bench, item, {"options": ["red", "blue"]})
    record(bench, item, {"matched": 1})
    assert bench.db.facts(item)["matched"] == "blue"
    record(bench, item, {"matched": None})
    assert "matched" not in bench.db.facts(item)


def test_the_operator_answers_a_yes_or_no_fact_with_yes_or_no(bench):
    boolean = fact_type(bench.project.config.facts["go"])
    assert boolean.yes_no
    assert boolean.answer("Yes", None, None) is True and boolean.answer("no", None, None) is False
    for text, option in (("maybe", None), (None, 1)):
        with pytest.raises(SwarmError, match="answer yes or no"):
            boolean.answer(text, option, None)


def test_the_operator_answers_any_other_fact_with_their_own_text_or_the_number_of_a_choice(bench):
    text = fact_type(bench.project.config.facts["notes"])
    assert not text.yes_no
    assert text.answer(" my own words ", None, ["red", "blue"]) == "my own words"
    assert text.answer(None, 2, ["red", "blue"]) == "blue"
    with pytest.raises(SwarmError, match="choose an option from 1 to 2"):
        text.answer(None, 3, ["red", "blue"])
    with pytest.raises(SwarmError, match="no options to choose from"):
        text.answer(None, 1, None)
    with pytest.raises(SwarmError, match="one of an option number or your own text"):
        text.answer("words", 1, ["red"])


@pytest.mark.parametrize("fact, message", [
    ({"type": "tuple"}, "unknown type 'tuple'"),
    ({"type": "option"}, "`choices` names the fact holding the list"),
    ({"type": "text", "choices": "options"}, "`choices` names the fact holding the list"),
    ({"type": "option", "choices": "nothing"}, "chooses from 'nothing', which is not a fact"),
    ({"type": "children"}, "`creates` says where created items go"),
    ({"type": "text", "creates": {"state": "start"}}, "`creates` says where created items go"),
    ({"type": "questions", "creates": {"state": "nowhere"}}, "created items enter unknown state 'nowhere'"),
    ({"type": "questions", "creates": {"state": "start", "kind": "epic"}}, "kind 'epic', which is not in kinds"),
    ({"type": "questions", "creates": {"state": "start", "parts": {"colour": "notes"}}}, "unknown question parts colour"),
    ({"type": "questions", "creates": {"state": "start", "parts": {"options": "nothing"}}}, "names fact 'nothing', which is not in the facts table"),
    ({"type": "children", "creates": {"state": "start", "parts": {"options": "options"}}}, "children have no `parts`"),
    ({"type": "children", "creates": {"state": "start", "files_first": {"fact": "notes", "title": "t", "state": "start"}}},
     "files_first.fact must be a fact of type files"),
    ({"type": "children", "creates": {"state": "start", "files_first": {"fact": "drafts", "title": "t", "state": "nowhere"}}},
     "files_first enters unknown state 'nowhere'"),
    ({"type": "one_of"}, "needs `values`"),
    ({"type": "one_of", "values": []}, "needs `values`"),
    ({"type": "text", "values": ["a"]}, "`values` lists what the fact may hold"),
    ({"type": "pieces", "carries": ["nope"]}, "names fact 'nope', which is not in the facts table"),
    ({"type": "pieces", "carries": ["questions"]}, "a piece cannot carry 'questions'"),
    ({"type": "pieces", "carries": ["requests"]}, "a piece cannot carry 'requests'"),
    ({"type": "text", "carries": ["notes"]}, "`carries` names the facts each piece carries"),
    ({"type": "pieces", "carries": ["kind"]}, "a piece cannot carry 'kind'"),
    ({"type": "pieces", "carries": ["findings"]}, "a piece cannot carry 'findings'"),
    ({"type": "pieces", "carries": ["matched"]}, "a piece cannot carry 'matched'"),
    ({"type": "pieces", "carries": ["drafts"]}, "a piece cannot carry 'drafts'"),
])
def test_an_entry_in_the_facts_table_that_its_type_cannot_honour_is_refused(fact, message):
    with pytest.raises(ConfigError) as e:
        bench_module.config(machine(odd=fact))
    assert "fact 'odd'" in str(e.value) and message in str(e.value)
