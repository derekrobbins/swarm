"""The orchestrator: pickup order, concurrency across model servers, and recovery after a crash."""

from __future__ import annotations

import subprocess
import sys

import pytest

from driver import LEAF, Driver
from swarm.db import Db
from swarm.orchestrator import Orchestrator

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


def _first_run(h: Driver, item: int, skill: str) -> str:
    return h.runs(item, skill)[0]["at"]


def test_items_are_picked_up_highest_impact_first(h):
    h.script.write(LEAF)
    for item_id, impact in ((1, 1), (2, 5), (3, 3)):
        h.script.add(f"classify#{item_id}", {"result": {"kind": "feature", "impact": impact, "title": f"i{item_id}"}})
    low, high, mid = h.propose("low"), h.propose("high"), h.propose("mid")
    h.run()
    order = sorted((low, high, mid), key=lambda i: _first_run(h, i, "expand"))
    assert order == [high, mid, low]


def test_ties_go_to_the_item_closest_to_done_then_the_oldest(h):
    h.script.write(LEAF)
    first = h.propose("first")
    second = h.propose("second")
    h.run()
    # Same impact: once the first is ahead in the flow it stays ahead, so it finishes first.
    assert h.runs(first, "review")[0]["at"] < h.runs(second, "code")[0]["at"]
    assert _first_run(h, first, "classify") < _first_run(h, second, "classify")


def test_the_operators_impact_wins_over_the_workers(h):
    h.script.write(LEAF)
    a = h.propose("a")
    b = h.propose("b")
    h.cli("impact", h.ref(b), "5")
    h.run()
    assert h.item(b)["impact"] == 5 and h.item(a)["impact"] == 3
    assert _first_run(h, b, "expand") < _first_run(h, a, "expand")
    assert "impact" in h.history(b)["facts"]  # the worker's own judgment is still recorded


def test_each_model_server_takes_one_worker_at_a_time_and_more_servers_add_capacity(h):
    h.write_central(model_servers={"gpu": {"url": "http://a.invalid", "slots": 1}, "gpu2": {"url": "http://b.invalid", "slots": 1}},
                    models={"m": {"id": "fake", "servers": ["gpu", "gpu2"], "context_window": 8192}})
    h.script.write({**LEAF, "classify": [{"delay": 0.3, "result": {"kind": "feature", "impact": 3, "title": "t"}}]})
    items = [h.propose(f"item {n}") for n in range(4)]
    h.run()
    runs = [r for i in items for r in h.runs(i)]
    assert {r["server"] for r in runs} == {"gpu", "gpu2"}
    for server in ("gpu", "gpu2"):
        spans = sorted((r["at"], r["ended_at"]) for r in runs if r["server"] == server)
        assert all(prev[1] <= nxt[0] for prev, nxt in zip(spans, spans[1:])), f"{server} ran two workers at once"
    classify = sorted((r["at"], r["ended_at"]) for r in runs if r["skill"] == "classify")
    assert classify[1][0] < classify[0][1], "two servers should classify two items at once"


def test_startup_releases_leftover_claims_and_removes_leftover_working_copies(h):
    from swarm.app import Swarm

    h.script.write(LEAF)
    item = h.propose()
    # A crashed orchestrator left the item claimed and a working copy behind.
    crashed = Swarm()
    assert crashed.db.claim(item, "dead-orchestrator")
    crashed.close()
    stray = h.home / "data" / "working-copies" / "1" / "item1-dead"
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(stray), "main"], cwd=h.project_folder(), check=True)
    assert h.item(item)["claimed"]

    h.run()
    assert not stray.exists()
    assert "dead" not in h.git("worktree", "list")
    assert h.item(item)["state"] == "merge" and not h.item(item)["claimed"]
    assert any(e["type"] == "claim_released" for e in h.history(item)["events"])


def test_rejecting_an_item_stops_it_and_its_unfinished_children(h):
    h.script.write({**LEAF, "decompose": [{"result": {"children": [
        {"title": "a", "description": "a", "blockers": []},
        {"title": "b", "description": "b", "blockers": [0]},
    ]}}]})
    h.script.add("spec#1", {"result": {"spec": "big", "small_enough": False, "size_reason": "big"}})
    h.script.add("review#2", {"result": {"review_passed": False, "review_notes": "no"}})
    h.write_central(limits={"visit_limit": 1})
    parent = h.propose()
    h.run()
    assert h.item(2)["stalled"]
    out = h.cli("reject", h.ref(parent))
    assert out.strip() == "Moved app#1, app#3, app#2 to rejected."
    assert {i["state"] for i in h.items()} == {"rejected"}
    assert not any(i["stalled"] for i in h.items())
    h.run()
    assert {i["state"] for i in h.items()} == {"rejected"}


def test_status_shows_every_project_and_its_items(h):
    h.cli("new", "other")
    h.propose("one")
    h.propose("two", project="other")
    names = [(p["project"], [i["title"] for i in p["items"]]) for p in h.status()]
    assert names == [("app", ["one"]), ("other", ["two"])]
    assert "#1 [classify] one" in h.cli("status")


def test_one_orchestrator_serves_every_registered_project(h):
    h.cli("new", "other")
    h.write_project_config({"verification": PASS}, name="other")
    h.script.write(LEAF)
    a = h.propose("a")
    b = h.propose("b", project="other")
    h.run()
    assert h.item(a)["state"] == "merge" and h.item(b)["state"] == "merge"


def test_a_project_removed_while_swarm_run_works_is_skipped(h, monkeypatch):
    h.cli("new", "gone")
    h.write_project_config({"verification": PASS}, name="gone")
    h.script.write(LEAF)
    a = h.propose("a")
    h.propose("b", project="gone")
    armed: list[bool] = []
    candidates, listing = Orchestrator.candidates, Db.projects

    def picking(self, until_idle):
        armed.append(True)  # startup has loaded every project; from here on the trap is set
        return candidates(self, until_idle)

    def listed_then_removed(self):
        # As `swarm remove` from another terminal, or the web UI, would between the listing and the loading.
        rows = listing(self)
        gone = self.project("gone")
        if armed and gone is not None:
            self.remove_project(gone["id"])
        return rows

    with monkeypatch.context() as m:
        m.setattr(Orchestrator, "candidates", picking)
        m.setattr(Db, "projects", listed_then_removed)
        out = h.cli("run", "--until-idle")
    assert [p["project"] for p in h.status()] == ["app"]
    assert h.item(a)["state"] == "merge" and "skipping" not in out


def test_unknown_items_and_projects_are_reported(h):
    assert "no project named 'nope'" in h.cli("propose", "nope", "x", expect=1)
    assert "no item app#99" in h.cli("retry", "app#99", expect=1)
    assert "is not stalled" in h.cli("retry", h.ref(h.propose()), expect=1)


def test_an_item_with_no_impact_does_not_jump_ahead_of_important_work(h):
    h.script.write(LEAF)
    important = h.propose("important")
    h.cli("impact", h.ref(important), "5")
    question = h.research("which library?")
    h.run()
    assert _first_run(h, important, "classify") < _first_run(h, question, "expand")
