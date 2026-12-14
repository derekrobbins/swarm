"""Implementation, verification, review and merging, including every way they go back or stall."""

from __future__ import annotations

import sys

import pytest

from driver import LEAF, Driver

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.occupy_first_ids()  # so item ids differ from item numbers
    h.new()
    return h


def test_failed_verification_sends_the_item_back_to_code_with_the_output(h):
    h.script.write({**LEAF, "code": [
        {"result": {"summary": "forgot the file"}},
        {"result": {"summary": "added it"}, "files": {"hello.txt": "hi\n"}},
    ]})
    item = h.propose()
    h.run()
    assert h.path(item)[-4:] == ["code", "code", "review", "merge"]
    second = h.runs(item, "code")[1]
    assert "## verification" in second["inputs"] and "passed: false" in second["inputs"]


def test_verification_is_run_by_swarm_not_taken_on_the_workers_word(h):
    h.script.write({**LEAF, "code": [{"result": {"summary": "I definitely added hello.txt"}}]})
    h.write_central(limits={"visit_limit": 2})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["state"] == "code" and status["stalled"]
    assert h.history(item)["facts"]["verification"]["passed"] is False


def test_a_failed_review_sends_the_item_back_to_code_with_the_notes(h):
    h.script.write({**LEAF, "review": [
        {"result": {"review_passed": False, "review_notes": "add a trailing newline check"}},
        {"result": {"review_passed": True, "review_notes": "fine"}},
    ]})
    item = h.propose()
    h.run()
    assert h.path(item)[-5:] == ["code", "review", "code", "review", "merge"]
    assert "add a trailing newline check" in h.runs(item, "code")[1]["inputs"]


def test_the_reviewer_works_in_a_copy_with_the_change_and_sees_its_diff(h):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    (review,) = h.runs(item, "review")
    assert "hello.txt" in review["inputs"] and "+hi" in review["inputs"]
    (call,) = [c for c in h.script.calls() if c["context"]["skill"] == "review"]
    assert call["tools"] == ["read_files"]


def test_tools_are_limited_to_what_each_skill_declares(h):
    h.script.write(LEAF)
    h.propose()
    h.run()
    tools = {c["context"]["skill"]: c.get("tools") for c in h.script.calls()}
    assert tools["code"] == ["read_files", "edit_files", "run_commands"]
    for read_only in ("grill-arch", "grill", "spec", "review"):
        assert tools[read_only] == ["read_files"], read_only
    for model_call in ("classify", "expand"):
        assert tools[model_call] == [], model_call  # a worker with no working copy has no tools


def test_a_change_touching_project_configuration_is_rejected(h):
    h.script.write({**LEAF, "code": [{"result": {"summary": "weakened it"}, "files": {".swarm/config.yaml": "verification: 'true'\n", "hello.txt": "hi\n"}}]})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and status["state"] == "code"
    assert ".swarm/config.yaml" in status["stalled_reason"]
    assert all(r["outcome"] == "failed" for r in h.runs(item, "code"))
    assert "hello.txt" in (h.project_folder() / ".swarm" / "config.yaml").read_text()


def test_a_dead_code_workers_edits_are_discarded_and_the_work_retried_from_scratch(h):
    h.script.write({**LEAF, "code": [
        {"error": "model server went away", "files": {"junk.txt": "half done\n"}},
        {"result": {"summary": "ok"}, "files": {"hello.txt": "hi\n"}},
    ]})
    item = h.propose()
    h.run()
    assert [r["outcome"] for r in h.runs(item, "code")] == ["failed", "ok"]
    assert h.history(item)["facts"]["change"]["paths"] == ["hello.txt"]


def test_a_leaf_that_no_longer_merges_cleanly_goes_back_to_code(h):
    h.write_project_config({"verification": PASS})
    h.write_central(model_servers={"gpu": {"url": "http://a.invalid", "slots": 1}, "gpu2": {"url": "http://b.invalid", "slots": 1}},
                    models={"m": {"id": "fake", "servers": ["gpu", "gpu2"], "context_window": 8192}})
    children = {"result": {"children": [
        {"title": "one", "description": "one", "blockers": []},
        {"title": "two", "description": "two", "blockers": []},
    ]}}
    h.script.write({**LEAF, "decompose": [children]})
    h.script.add("spec#1", {"result": {"spec": "big", "small_enough": False, "size_reason": "big"}})
    h.script.add("code#2", {"result": {"summary": "one"}, "files": {"same.txt": "one\n"}},
                 {"result": {"summary": "one again"}, "files": {"same.txt": "two\none\n"}})
    h.script.add("code#3", {"result": {"summary": "two"}, "files": {"same.txt": "two\n"}})
    # Item 2's review is slow, so item 3 branches before item 2 merges, then merges first.
    h.script.add("review#2", {"delay": 1.5, "result": {"review_passed": True, "review_notes": "ok"}})
    h.propose()
    h.run()

    assert h.path(3)[-4:] == ["code", "review", "merge", "done"]
    assert h.path(2)[-7:] == ["code", "review", "merge", "code", "review", "merge", "done"]
    second_code = h.runs(2, "code")[1]
    assert "## merge_conflict" in second_code["inputs"] and "same.txt" in second_code["inputs"]
    assert h.item(1)["state"] == "merge"


def test_a_failed_worker_is_retried_then_the_item_stalls_and_retry_clears_it(h):
    h.script.write({**LEAF, "expand": [{"error": "boom"}, {"error": "boom again"}, {"result": {"description": "d", "research_requests": []}}]})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and status["state"] == "expand"
    assert status["stalled_reason"] == "expand failed 2 times; last error: boom again"
    assert "STALLED" in h.cli("status")

    h.run()  # a stalled item is not picked up
    assert len(h.runs(item, "expand")) == 2

    h.cli("retry", h.ref(item))
    assert not h.item(item)["stalled"]
    h.run()
    assert h.item(item)["state"] == "merge"


def test_swarm_ends_a_worker_that_runs_past_its_time_limit_and_counts_it_as_a_failure(h):
    h.write_central(skills={"expand": {"time_limit": 0.2}})
    h.script.write({**LEAF, "expand": [{"hang": 30, "stubborn": True}, {"result": {"description": "d", "research_requests": []}}]})
    item = h.propose()
    h.run()
    runs = h.runs(item, "expand")
    assert [r["outcome"] for r in runs] == ["timeout", "ok"]
    assert runs[0]["error"] == "timed out after 0.2s"
    assert h.item(item)["state"] == "merge"


def test_an_invalid_result_is_retried_with_the_errors_and_then_stalls_without_being_repaired(h):
    h.script.write({**LEAF, "classify": [{"result": {"kind": "spaceship", "impact": 9}}]})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and status["state"] == "classify" and status["kind"] is None
    assert "classify returned an invalid result 2 times" in status["stalled_reason"]
    runs = h.runs(item, "classify")
    assert [r["outcome"] for r in runs] == ["invalid", "invalid"]
    assert runs[0]["result"] == {"kind": "spaceship", "impact": 9}
    feedback = [c["feedback"] for c in h.script.calls() if c["context"]["skill"] == "classify"]
    assert feedback[0] is None and "impact" in feedback[1] and "title" in feedback[1]


def test_an_endless_loop_stalls_at_the_visit_limit_and_retry_lets_it_continue(h):
    h.write_central(limits={"visit_limit": 2})
    h.script.write({**LEAF, "review": [
        {"result": {"review_passed": False, "review_notes": "no"}},
        {"result": {"review_passed": False, "review_notes": "still no"}},
        {"result": {"review_passed": True, "review_notes": "ok"}},
    ]})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and status["stalled_reason"] == "visit limit reached: entered 'code' 2 times"
    assert status["state"] == "review"
    h.cli("retry", h.ref(item))
    h.run()
    assert h.item(item)["state"] == "merge"


def test_an_item_with_no_state_it_may_enter_stalls(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"expand": {"next": ["grill-arch"]}}})
    h.script.write({**LEAF, "expand": [{"result": {"description": "", "research_requests": []}}]})
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and status["state"] == "expand"
    assert status["stalled_reason"] == "no state it may enter after 'expand'; requirements failed for grill-arch"


def test_without_a_verification_command_the_item_stalls_at_code(h):
    h.write_project_config({})
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    status = h.item(item)
    assert status["stalled"] and "no verification command" in status["stalled_reason"]


def test_working_copies_are_removed_when_workers_end(h):
    h.script.write({**LEAF, "expand": [{"error": "boom"}, {"result": {"description": "d", "research_requests": []}}]})
    h.propose()
    h.run()
    leftover = list((h.home / "data" / "working-copies").rglob("*"))
    assert leftover == [] or all(p.is_dir() and not any(p.iterdir()) for p in leftover)
    assert h.git("worktree", "list").count("\n") == 1
