"""A new constraint or preference is checked against the main branch's code and in-flight
work. The operator decides whether conflicting written code is reworked; in-flight work
that would not follow it is sent back to wait for it, then refined again."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from driver import LEAF, Driver, question

PASS = f'"{sys.executable}" -c "pass"'
DRAFT = [{"path": "AGENTS.md", "content": "Store every date in UTC.\n"}]
NO_CONFLICTS = {"main_code_conflicts": [], "inflight_code_conflicts": [], "inflight_plan_conflicts": [],
                "rework_tradeoffs": "none", "rework_recommended": False}


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.occupy_first_ids()  # so item ids differ from item numbers
    h.new(verification=PASS)
    h.script.write(LEAF)
    return h


def _next_id(h: Driver) -> int:
    return len(h.items()) + 1


def _constraint(h: Driver, kind: str = "constraint", **conflicts: Any) -> int:
    """Propose a constraint whose conflict check finds `conflicts`."""
    cid = _next_id(h)
    h.script.add(f"classify#{cid}", {"result": {"kind": kind, "impact": 3, "title": "Dates in UTC"}})
    h.script.add(f"record#{cid}", {"result": {"drafts": DRAFT}})
    h.script.add(f"find-conflicts#{cid}", {"result": {**NO_CONFLICTS, **conflicts}})
    h.script.add(f"code#{cid}", {"result": {"summary": "recorded the constraint"}})  # the draft is the change
    for n, piece in enumerate(conflicts.get("main_code_conflicts") or [], 2):  # after the steering-document child
        h.script.add(f"code#{cid + n}", {"result": {"summary": piece}, "files": {f"rework{n}.txt": "utc\n"}})
    assert h.propose("store every date in UTC") == cid
    return cid


def _in_flight_with_written_code(h: Driver) -> int:
    """A feature that is implemented and waits for the operator to merge it into main."""
    _changes_each_time(h, _next_id(h))
    item = h.propose("say hello")
    h.run()
    assert h.item(item)["state"] == "merge"
    return item


def _in_flight_waiting_on_a_question(h: Driver) -> tuple[int, int]:
    """A feature still being refined: it waits for the operator to answer a question."""
    item = _next_id(h)
    _changes_each_time(h, item)
    h.script.add(f"grill-arch#{item}", {"result": {"questions": [question("Which greeting?", ["hi", "hello"])]}},
                 {"result": {"questions": []}})
    h.script.add("consequential", {"result": {"consequential": True, "consequential_reason": "taste"}})
    assert h.propose("say hello") == item
    h.run()
    (q,) = [i for i in h.items() if i["kind"] == "question"]
    assert h.item(item)["state"] == "questions" and q["state"] == "ask-operator"
    return item, q["number"]


def _changes_each_time(h: Driver, item: int) -> None:
    """The item's implementer writes something new each time it runs."""
    h.script.add(f"code#{item}", *[{"result": {"summary": f"v{n}"}, "files": {"hello.txt": f"hello {n}\n"}} for n in range(1, 4)])


def _entered(h: Driver, item: int, state: str, nth: int = 1) -> str:
    times = [e["at"] for e in h.history(item)["events"] if e["type"] == "transition" and e["to"] == state]
    return times[nth - 1]


@pytest.mark.parametrize("kind", ["constraint", "preference"])
def test_without_conflicts_it_is_one_change_recording_it_in_a_steering_document(h, kind):
    item = _constraint(h, kind)
    h.run()
    assert h.path(item) == [
        "classify", "expand", "conflicts", "grill-arch", "grill", "record", "spec", "code", "review", "merge",
    ]
    assert h.history(item)["children"] == []
    assert h.item(item)["awaiting"] is None
    assert "Store every date in UTC." in h.git("show", f"swarm/{item}:AGENTS.md")


def test_a_constraint_that_drafts_no_steering_document_cannot_be_specified(h):
    cid = _next_id(h)
    h.script.add(f"classify#{cid}", {"result": {"kind": "constraint", "impact": 3, "title": "UTC"}})
    h.script.add(f"record#{cid}", {"result": {"drafts": []}}, {"result": {"drafts": DRAFT}})
    h.script.add(f"find-conflicts#{cid}", {"result": NO_CONFLICTS})
    h.propose("store every date in UTC")
    h.run()
    assert h.path(cid)[5:8] == ["record", "record", "spec"]


def test_in_flight_plans_that_conflict_are_sent_back_without_asking_and_resume_once_it_is_merged(h):
    feature, q = _in_flight_waiting_on_a_question(h)
    constraint = _constraint(h, inflight_plan_conflicts=[feature])
    h.run()

    # The conflict check saw the in-flight work, but neither the question nor itself.
    (check,) = h.runs(constraint, "find-conflicts")
    assert f"number: {feature}" in check["inputs"]
    assert f"number: {q}\n" not in check["inputs"] and f"number: {constraint}\n" not in check["inputs"]

    assert "ask-rework" not in h.path(constraint)
    assert h.path(constraint)[2:5] == ["conflicts", "send-back", "grill-arch"]
    assert h.item(feature)["state"] == "queued"
    assert h.history(feature)["blockers"] == [constraint]
    assert h.item(q)["state"] == "ask-operator"  # a question is a decision, not work: it stays

    # Answering the question is not enough: the feature waits until the constraint is done.
    h.answer(q, option=1)
    h.run()
    assert h.item(feature)["state"] == "queued"
    assert h.item(constraint)["state"] == "merge"

    h.operator_merges(constraint)
    h.run()
    assert h.item(constraint)["state"] == "done"
    assert h.path(feature)[-1] == "merge"
    assert _entered(h, feature, "expand", 2) > _entered(h, constraint, "done")


def test_conflicting_written_code_waits_for_the_operator_to_decide(h):
    feature = _in_flight_with_written_code(h)
    constraint = _constraint(h, main_code_conflicts=["Convert a.py to UTC"], inflight_code_conflicts=[feature],
                             rework_tradeoffs="Rework costs two changes.", rework_recommended=True)
    h.run()
    assert h.item(constraint)["state"] == "ask-rework"
    assert h.item(feature)["state"] == "merge"  # nothing is sent back before the decision
    awaiting = h.item(constraint)["awaiting"]
    assert awaiting["command"] == "rework" and awaiting["yes_no"] is True
    assert awaiting["shows"]["main_code_conflicts"] == ["Convert a.py to UTC"]
    assert awaiting["shows"]["inflight_code_conflicts"] == [feature]
    assert awaiting["shows"]["rework_recommended"] is True
    out = h.cli("status")
    assert f"reply with: swarm rework app#{constraint} yes | no" in out
    assert "rework_tradeoffs: Rework costs two changes." in out

    assert "answer yes or no" in h.cli("rework", h.ref(constraint), "maybe", expect=1)
    assert "answer yes or no" in h.cli("rework", h.ref(constraint), "--option", "1", expect=1)
    assert "not waiting for 'rework'" in h.cli("rework", h.ref(feature), "yes", expect=1)


def test_rework_makes_one_child_per_conflict_after_the_steering_document_and_sends_in_flight_code_back(h):
    feature = _in_flight_with_written_code(h)
    constraint = _constraint(h, main_code_conflicts=["Convert a.py to UTC", "Convert b.py to UTC"],
                             inflight_code_conflicts=[feature])
    h.run()
    assert f"Set rework_existing on item app#{constraint}.\n" == h.cli("rework", h.ref(constraint), "yes")
    h.run()

    assert h.path(constraint)[2:6] == ["conflicts", "ask-rework", "send-back", "grill-arch"]
    assert h.item(feature)["state"] == "queued"
    assert h.history(feature)["blockers"] == [constraint]

    first, *rework = h.history(constraint)["children"]
    assert [h.item(c)["request"] for c in rework] == ["Convert a.py to UTC", "Convert b.py to UTC"]
    assert all(h.item(c)["kind"] == "bug" for c in rework)
    assert h.item(first)["title"] == "Record the drafted steering documents"
    assert all(h.history(c)["blockers"] == [first] for c in rework)
    assert all(h.item(c)["state"] == "done" for c in [first, *rework])
    assert h.path(constraint)[-2:] == ["children", "merge"]

    h.operator_merges(constraint)
    h.run()
    # The feature is refined again on top of the constraint, and its new change merged again.
    assert h.item(feature)["state"] == "merge"
    assert _entered(h, feature, "expand", 2) > _entered(h, constraint, "done")
    assert len(h.runs(feature, "code")) == 2
    assert "AGENTS.md" in h.git("ls-tree", "--name-only", f"swarm/{feature}")


def test_without_rework_the_constraint_is_one_change_and_written_code_stays(h):
    feature = _in_flight_with_written_code(h)
    constraint = _constraint(h, main_code_conflicts=["Convert a.py to UTC"], inflight_code_conflicts=[feature])
    h.run()
    h.cli("rework", h.ref(constraint), "no")
    h.run()
    assert h.path(constraint)[2:5] == ["conflicts", "ask-rework", "grill-arch"]
    assert h.history(constraint)["children"] == []
    assert h.path(constraint)[-1] == "merge"
    assert h.item(feature)["state"] == "merge"
    assert h.history(feature)["blockers"] == []


def test_rejecting_the_constraint_releases_the_work_it_sent_back(h):
    feature = _in_flight_with_written_code(h)
    constraint = _constraint(h, inflight_plan_conflicts=[feature])
    h.run()
    assert h.item(feature)["state"] == "queued"
    h.cli("reject", h.ref(constraint))
    h.run()
    assert h.item(constraint)["state"] == "rejected"
    assert h.item(feature)["state"] == "merge"
    assert h.path(feature)[-9:-7] == ["queued", "expand"]


def test_a_conflict_check_may_not_name_its_own_work(h):
    cid = _next_id(h)
    h.script.add(f"classify#{cid}", {"result": {"kind": "constraint", "impact": 3, "title": "UTC"}})
    h.script.add(f"record#{cid}", {"result": {"drafts": DRAFT}})
    h.script.add(f"find-conflicts#{cid}", {"result": {**NO_CONFLICTS, "inflight_plan_conflicts": [cid, 99]}},
                 {"result": NO_CONFLICTS})
    h.propose("store every date in UTC")
    h.run()
    runs = h.runs(cid, "find-conflicts")
    assert [r["outcome"] for r in runs] == ["invalid", "ok"]
    assert f"item {cid} is part of this item's own work" in runs[0]["error"]
    assert "there is no item 99 in this project" in runs[0]["error"]
    # The retry was told what was wrong.
    calls = [c for c in h.script.calls() if c["context"]["skill"] == "find-conflicts"]
    assert "part of this item's own work" in calls[1]["feedback"]


def test_send_back_and_create_children_name_facts_of_the_right_types(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"send-back": {"steps": [
        {"action": "send_back", "with": {"items": "description", "state": "queued"}}]}}})
    assert "items must name a fact of type items" in h.cli("propose", "app", "x", expect=1)
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"spec": {"steps": [
        {"skill": "spec", "reads": ["request"], "writes": ["spec", "small_enough", "size_reason"]},
        {"action": "create_children", "with": {"from": "spec", "via": "children"}}]}}})
    assert "from must name a fact of type text_list" in h.cli("propose", "app", "x", expect=1)
