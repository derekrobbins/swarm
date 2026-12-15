"""What `swarm status` shows about each item."""

from __future__ import annotations

import sys

import pytest

from driver import LEAF, WAITS, Driver, included_machine, poke_machine
from swarm.config import deep_merge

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


def test_an_item_resting_in_a_state_with_attention_needs_attention(h):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    assert h.item(item)["attention"] is None  # not yet picked up, so not resting
    h.run()
    assert h.item(item)["attention"] == {"why": "state", "text": "press the button", "shows": {"link": "http://x/1"}}
    out = h.cli("status")
    assert "! needs you: press the button" in out and "link: http://x/1" in out


def test_an_item_waiting_for_a_command_needs_attention(h):
    h.write_project_machine(poke_machine({"action": "wait"}, {"decide": {"help": "decide it", "set": {"fact": "flag", "states": ["poke"]}}}))
    item = h.poke()
    h.run()
    assert h.item(item)["attention"] == {"why": "command", "text": "decide it", "shows": {}}


def test_a_stalled_item_needs_attention_with_its_reason(h):
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}, "attention": {"text": "never shown"}}))
    item = h.poke()
    h.run()  # poked cannot be entered, so the item stalls
    attention = h.item(item)["attention"]
    assert attention["why"] == "stalled" and "no state it may enter" in attention["text"]


@pytest.mark.parametrize("states, message", [
    ({"poked": {"attention": {"text": "x"}}}, "state 'poked' is terminal, so no item waits there for the operator"),
    ({"poke": {"attention": {"text": "x", "shows": ["nope"]}}}, "names fact 'nope', which is not in the facts table"),
    ({"poke": {"attention": {"text": ""}}}, "is invalid"),
])
def test_a_misplaced_or_malformed_attention_is_refused(h, states, message):
    machine = poke_machine(WAITS)
    machine["states"] = deep_merge(machine["states"], states)
    h.write_project_machine(machine)
    assert message in h.cli("poke", "app", "x", expect=1)


def test_a_project_whose_configuration_cannot_be_read_is_listed_with_why(h):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})   # the item's state is gone, too
    (project,) = h.status("app")
    assert "unknown state 'nowhere'" in project["error"]
    assert [i["number"] for i in project["items"]] == [item] and project["items"][0]["finished"] is False
    assert "configuration cannot be read: " in h.cli("status")


def test_the_included_machine_marks_the_wait_for_the_operators_merge(h):
    assert included_machine()["states"]["merge"]["attention"] == {
        "text": "merge the integration branch into main", "shows": ["pull_request"]}
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.item(item)["state"] == "merge" and h.item(item)["attention"]["why"] == "state"
    assert h.item(item)["finished"] is False and h.status("app")[0]["error"] is None
    h.operator_merges(item)
    h.run()
    assert h.item(item)["finished"] is True and h.item(item)["attention"] is None
