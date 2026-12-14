"""What `swarm status` shows about each item."""

from __future__ import annotations

import sys

import pytest

from driver import Driver

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


def test_a_fact_with_a_mark_is_shown_in_status_while_it_is_not_empty(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({
        "facts": {"flag": {"type": "text", "mark": "flagged"}},
        "commands": {"poke": {"help": "poke", "create": {"state": "poke"}}},
        "states": {
            "poke": {"action": "set_facts", "with": {"flag": "x"}, "next": ["poked"], "requires": [{"no_fact": "flag"}]},
            "poked": {"requires": [{"has_fact": "flag"}]},
        },
    })
    out = h.cli("poke", "app", "something")
    item = int(out.split("#")[1].split()[0])
    assert h.item(item)["marks"] == []
    h.run()
    assert h.item(item)["marks"] == ["flagged"]
    assert "flagged" in h.cli("status")


def test_a_note_step_adds_its_text_to_the_items_history(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({
        "facts": {"flag": {"type": "text"}},
        "commands": {"poke": {"help": "poke", "create": {"state": "poke"}}},
        "states": {
            "poke": {"steps": [{"action": "note", "with": {"text": "limit reached"}}, {"action": "set_facts", "with": {"flag": "x"}}],
                     "next": ["poked"], "requires": [{"no_fact": "flag"}]},
            "poked": {"requires": [{"has_fact": "flag"}]},
        },
    })
    out = h.cli("poke", "app", "something")
    item = int(out.split("#")[1].split()[0])
    h.run()
    assert {"type": "note", "detail": "limit reached"}.items() <= next(
        e for e in h.history(item)["events"] if e["type"] == "note").items()


@pytest.mark.parametrize("settings", [{}, {"text": ""}, {"text": "x", "more": "y"}])
def test_a_note_needs_exactly_its_text(h, settings):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {
        "noting": {"steps": [{"action": "note", "with": settings}], "next": ["done"], "requires": ["has_kind"]}}})
    assert "note" in h.cli("propose", "app", "x", expect=1)
