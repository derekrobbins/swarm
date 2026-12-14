"""Items too large to implement are decomposed into children that are refined, built and merged."""

from __future__ import annotations

import sys

import pytest

from driver import LEAF, Driver

PASS = f'"{sys.executable}" -c "pass"'
TOO_LARGE = {"result": {"spec": "Two files.", "small_enough": False, "size_reason": "two concerns"}}
SMALL = {"result": {"spec": "One file.", "small_enough": True, "size_reason": "one concern"}}


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.occupy_first_ids()  # so item ids differ from item numbers
    h.new(verification=PASS)
    return h


def _two_children(with_blocker: bool = True) -> dict:
    return {"result": {"children": [
        {"title": "Write a", "description": "Create a.txt", "blockers": []},
        {"title": "Write b", "description": "Create b.txt", "blockers": [0] if with_blocker else []},
    ]}}


def test_a_large_item_becomes_children_that_finish_it_once_the_operator_merges(h):
    h.script.write({**LEAF, "spec": [SMALL], "decompose": [_two_children()]})
    h.script.add("spec#1", TOO_LARGE)
    h.script.add("code#2", {"result": {"summary": "a"}, "files": {"a.txt": "a\n"}})
    h.script.add("code#3", {"result": {"summary": "b"}, "files": {"b.txt": "b\n"}})
    parent = h.propose()
    h.cli("impact", h.ref(parent), "4")
    h.run()

    items = {i["number"]: i for i in h.items()}
    assert set(items) == {1, 2, 3}
    assert items[2]["parent_number"] == 1 and items[2]["title"] == "Write a"
    assert items[2]["impact"] == 4 and items[3]["impact"] == 4  # children inherit impact
    assert h.path(2)[:2] == ["queued", "expand"]  # children wait for their blockers, then start at expansion
    entered = lambda item, state: next(e["at"] for e in h.history(item)["events"] if e["type"] == "transition" and e["to"] == state)  # noqa: E731
    assert entered(3, "expand") > entered(2, "done")  # b waited in queued until its blocker a was done
    assert h.path(2)[-1] == "done" and h.path(3)[-1] == "done"
    assert h.history(3)["blockers"] == [2]
    assert h.path(1)[-3:] == ["spec", "children", "merge"]

    integration = h.git("ls-tree", "--name-only", "swarm/1")
    assert "a.txt" in integration and "b.txt" in integration
    h.operator_merges(1)
    h.run()
    assert h.item(1)["state"] == "done"


def test_a_child_is_not_picked_up_until_its_blockers_are_done(h):
    h.script.write({**LEAF, "spec": [SMALL], "decompose": [_two_children()]})
    h.script.add("spec#1", TOO_LARGE)
    h.propose()
    h.run()
    blocker_done_at = next(e["at"] for e in h.history(2)["events"] if e["type"] == "transition" and e["to"] == "done")
    first_run_of_dependent = h.runs(3)[0]["at"]
    assert first_run_of_dependent > blocker_done_at


def test_drafted_steering_documents_reach_the_repository_as_a_first_child_that_blocks_the_rest(h):
    draft = {"path": "docs/adr/0001-use-text.md", "content": "# Use text\n"}
    h.script.write({**LEAF, "spec": [SMALL], "decompose": [_two_children(with_blocker=False)]})
    h.script.add("record#1", {"result": {"drafts": [draft]}})
    h.script.add("spec#1", TOO_LARGE)
    h.script.add("code#2", {"result": {"summary": "the drafts were already written"}})
    parent = h.propose()
    h.run()

    first = h.items()[1]
    assert first["number"] == 2 and first["title"] == "Record the drafted steering documents"
    assert h.path(2)[0] == "code"
    assert h.history(3)["blockers"] == [2] and h.history(4)["blockers"] == [2]
    assert h.history(2)["facts"]["change"]["paths"] == ["docs/adr/0001-use-text.md"]
    assert "0001-use-text.md" in h.git("ls-tree", "-r", "--name-only", f"swarm/{parent}")
    assert all(h.path(i)[-1] == "done" for i in (2, 3, 4))


def test_a_small_item_carries_its_drafted_documents_in_its_own_change(h):
    draft = {"path": "GLOSSARY.md", "content": "# Glossary\n"}
    h.script.write({**LEAF, "record": [{"result": {"drafts": [draft]}}],
                    "code": [{"result": {"summary": "x"}, "files": {"x.txt": "x\n"}}]})
    item = h.propose()
    h.run()
    assert sorted(h.history(item)["facts"]["change"]["paths"]) == ["GLOSSARY.md", "x.txt"]


def test_decomposition_beyond_the_depth_limit_stalls(h):
    h.write_central(limits={"depth_limit": 1})
    h.script.write({**LEAF, "spec": [TOO_LARGE], "decompose": [_two_children(with_blocker=False)]})
    h.propose()
    h.run()
    child = h.item(2)
    assert child["stalled"] and child["stalled_reason"] == "decomposition depth limit reached (1)"
    assert child["state"] == "spec"


def test_blockers_may_only_point_at_earlier_children(h):
    bad = {"result": {"children": [{"title": "a", "description": "a", "blockers": [1]},
                                   {"title": "b", "description": "b", "blockers": []}]}}
    h.script.write({**LEAF, "spec": [TOO_LARGE], "decompose": [bad, _two_children()]})
    item = h.propose()
    h.run()
    runs = h.runs(item, "decompose")
    assert runs[0]["outcome"] == "invalid" and "earlier children" in runs[0]["error"]
    assert runs[1]["outcome"] == "ok"


def test_an_action_creates_children_from_pieces_with_the_facts_they_carry(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({
        "facts": {
            "source": {"type": "one_of", "values": ["codebase", "web"]},
            "requests": {"type": "pieces", "carries": ["source"]},
            "parts": {"type": "children", "creates": {"state": "part"}},
        },
        "commands": {"split": {"help": "split", "create": {"state": "split"}}},
        "states": {
            "split": {"steps": [
                {"action": "set_facts", "with": {"requests": [{"title": "Tetris", "description": "what Tetris is", "source": "web"}]}},
                {"action": "create_children", "with": {"from": "requests", "via": "parts"}},
            ], "next": ["split-done"], "requires": [{"no_children": "parts"}]},
            "split-done": {"requires": [{"has_children": "parts"}]},
            "part": {"requires": [{"has_fact": "source"}]},
        },
    })
    out = h.cli("split", "app", "something")
    item = int(out.split("#")[1].split()[0])
    h.run()
    (child,) = [i for i in h.items() if i["parent_number"] == item]
    assert (child["title"], child["request"]) == ("Tetris", "what Tetris is")
    assert h.history(child["number"])["facts"]["source"] == "web"
