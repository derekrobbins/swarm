"""What `swarm status` shows about each item."""

from __future__ import annotations

import sys

import pytest

from harness import Harness

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Harness:
    h = Harness(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


def test_a_fact_with_a_mark_is_shown_in_status_while_it_is_not_empty(h):
    h.write_project_config({
        "verification": PASS,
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
