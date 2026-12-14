"""Requirements: named checks on an item's facts, relations and visits."""

from __future__ import annotations

import pytest

from bench import Bench
from swarm.errors import ConfigError
from swarm.items import ItemContext
from swarm.machine import ItemView, passes, validate_requirements


def view(**kw) -> ItemView:
    return ItemView(id=1, number=1, kind="feature", state="s", impact=3, parent_id=None, parent_number=None, origin=None, depth=0, **kw)


def test_visits_below_counts_entries_into_the_named_state():
    rule = [{"visits_below": {"state": "researching", "count": 5}}]
    assert passes(rule, view(visits={"researching": 4}))
    assert not passes(rule, view(visits={"researching": 5}))
    assert passes(rule, view())


def test_fact_is_compares_a_fact_with_a_value():
    assert passes([{"fact_is": ["source", "web"]}], view(facts={"source": "web"}))
    assert not passes([{"fact_is": ["source", "web"]}], view(facts={"source": "codebase"}))
    assert not passes([{"fact_is": ["source", "web"]}], view())


@pytest.mark.parametrize("entry", [
    {"visits_below": "researching"}, {"visits_below": {"state": "x"}}, {"visits_below": {"state": "x", "count": "5"}},
    {"visits_below": {"state": "x", "count": 5, "extra": 1}}, {"fact_is": "source"}, {"fact_is": ["source"]},
])
def test_malformed_arguments_are_refused(entry):
    with pytest.raises(ConfigError):
        validate_requirements([entry], "test")


def test_an_items_view_counts_its_entries_into_each_state(tmp_path):
    bench = Bench(tmp_path)
    item = bench.create()
    bench.db.set_fact(item, "go", True)
    bench.items.route(ItemContext(bench.db, bench.project, item), "start", "go")
    assert ItemContext(bench.db, bench.project, item).view().visits == {"start": 1, "middle": 1}
