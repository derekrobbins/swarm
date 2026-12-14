"""The item lifecycle: every change to where an item rests, and what that sets off."""

from __future__ import annotations

import pytest

from bench import Bench
from swarm.items import ItemContext
from swarm.modules.contracts import ISSUE_TRACKING


class Tracker:
    """An Issue Tracking stand-in that remembers each state it was shown."""

    def __init__(self, fail: bool = False):
        self.seen: list[tuple[int, str, bool]] = []
        self.fail = fail

    def mirror_issue(self, repository, item, external_id):
        if self.fail:
            raise RuntimeError("tracker unavailable")
        self.seen.append((item["number"], item["state"], item["stalled"]))
        return {"external_id": f"issue-{item['number']}"}


@pytest.fixture
def bench(tmp_path) -> Bench:
    return Bench(tmp_path)


def _family(bench: Bench) -> tuple[int, int, int]:
    """A parent, its child, and an item the child blocks, all resting."""
    parent = bench.create("parent")
    child = bench.create("child", parent=bench.row(parent))
    dependent = bench.create("dependent")
    bench.db.add_blocker(dependent, child)
    for item in (parent, child, dependent):
        bench.rest(item)
    return parent, child, dependent


def test_a_resting_item_stays_at_rest_until_something_wakes_it(bench):
    item = bench.create()
    bench.rest(item)
    assert bench.resting(item)
    bench.items.wake(item)
    assert not bench.resting(item)


def test_resting_does_not_undo_a_wake_that_came_after_the_item_was_picked_up(bench):
    item = bench.create()
    picked_up = bench.row(item)["wakes"]
    bench.items.wake(item)  # another transition changed something while this one was deciding to rest
    bench.items.rest(item, 60, since=picked_up)
    assert not bench.resting(item)


def test_routing_moves_an_item_to_the_first_state_it_may_enter_and_wakes_those_waiting_on_it(bench):
    parent, child, dependent = _family(bench)
    bench.db.set_fact(child, "go", True)
    assert bench.items.route(ItemContext(bench.db, bench.project, child), "start", "after start") == "middle"
    assert bench.row(child)["state"] == "middle"
    assert not any(bench.resting(i) for i in (parent, child, dependent))


def test_an_item_with_no_state_it_may_enter_is_stalled(bench):
    item = bench.create()
    assert bench.items.route(ItemContext(bench.db, bench.project, item), "start", "after start") is None
    assert bench.row(item)["stalled"] and "no state it may enter" in bench.row(item)["stalled_reason"]


def test_a_forced_move_wakes_the_item_its_parent_and_its_dependents(bench):
    parent, child, dependent = _family(bench)
    bench.items.move(child, "end", "rejected by the operator")
    assert bench.row(child)["state"] == "end"
    assert not any(bench.resting(i) for i in (parent, child, dependent))


def test_a_forced_move_starts_the_item_afresh(bench):
    item = bench.create()
    bench.db.set_fact(item, "go", True)
    bench.items.route(ItemContext(bench.db, bench.project, item), "start", "after start")
    bench.items.stall(item, "kept failing")
    assert bench.db.visits(item, "middle") == 1

    bench.items.move(item, "start", "sent back")
    assert not bench.row(item)["stalled"] and bench.row(item)["stalled_reason"] is None
    assert bench.db.visits(item, "middle") == 0


def test_starting_afresh_clears_the_stall_and_the_visits_and_wakes_the_item(bench):
    item = bench.create()
    bench.rest(item)
    bench.items.stall(item, "kept failing")
    bench.items.start_afresh(item)
    assert not bench.row(item)["stalled"] and not bench.resting(item)
    assert bench.db.visits(item, "start") == 0


def test_every_change_to_where_an_item_rests_is_mirrored_outward(tmp_path):
    tracker = Tracker()
    bench = Bench(tmp_path, modules={ISSUE_TRACKING: tracker})
    item = bench.create()
    bench.items.move(item, "middle", "by the operator")
    bench.items.stall(item, "kept failing")
    bench.items.start_afresh(item)
    assert tracker.seen == [(item, "start", False), (item, "middle", False), (item, "middle", True), (item, "middle", False)]
    assert bench.db.mirror_id(item, ISSUE_TRACKING) == f"issue-{item}"


def test_a_mirror_that_fails_never_affects_the_item(tmp_path):
    bench = Bench(tmp_path, modules={ISSUE_TRACKING: Tracker(fail=True)})
    item = bench.create()
    bench.items.move(item, "middle", "by the operator")
    assert bench.row(item)["state"] == "middle"
    assert any(e["type"] == "mirror_failed" for e in bench.db.history(item))


def test_without_a_readable_project_items_still_change_and_nothing_is_mirrored(bench):
    from swarm.items import Lifecycle

    item = bench.create()
    bench.items.stall(item, "its state is no longer in the configuration")
    Lifecycle(bench.db, None).start_afresh(item)
    assert not bench.row(item)["stalled"]
