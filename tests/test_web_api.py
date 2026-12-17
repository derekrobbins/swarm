"""What the web UI's JSON views carry."""

from __future__ import annotations

import json
import sys

import pytest

from driver import LEAF, WAITS, Driver, poke_machine
from swarm.app import Swarm
from swarm.errors import SwarmError

PASS = f'"{sys.executable}" -c "pass"'
NOTHING = {"error": "Nothing is at this address."}


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


@pytest.fixture
def web(h):
    with h.web() as web:
        yield web


def test_home_lists_what_needs_attention_and_each_projects_items(h, web):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    h.run()
    status, data = web.api("/api/home")
    assert status == 200 and data["attention"] == 1 and data["seq"] >= 1 and isinstance(data["lines"], list)
    entry = next(i for i in data["projects"][0]["items"] if i["number"] == item)
    assert entry["attention"]["text"] == "press the button" and "http://x/1" in json.dumps(entry["attention"]["shows"])
    assert "poke" in [c["name"] for c in data["projects"][0]["machine"]["commands"]]


def test_home_names_a_project_whose_configuration_cannot_be_read(h, web):
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})
    _, data = web.api("/api/home")
    assert "unknown state 'nowhere'" in data["projects"][0]["error"] and data["attention"] == 1


def test_the_project_view_carries_its_items_machine_and_removal_notice(h, web):
    item, q = h.waiting_question()
    status, data = web.api("/api/p/app")
    assert status == 200 and data["attention"] == 1 and "seq" in data
    project = data["project"]
    assert project["project"] == "app" and {i["number"] for i in project["items"]} >= {item, q}
    assert [s["name"] for s in project["machine"]["states"]] and project["machine"]["kinds"]
    assert str(h.project_folder()) in data["removal_notice"]


def test_the_item_view_shows_facts_findings_children_blockers_and_runs(h, web):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    status, data = web.api(f"/api/p/app/{item}")
    assert status == 200 and data["project"]["project"] == "app" and data["entry"]["number"] == item
    history = data["history"]
    assert "Create hello.txt containing hi." in json.dumps(history["facts"])
    assert {"findings", "children", "blockers", "events"} <= set(history)
    runs = [e for e in history["events"] if "inputs" in json.dumps(e) and "log" in json.dumps(e)]
    assert runs


def test_views_still_answer_when_the_projects_configuration_cannot_be_read(h, web):
    item, q = h.waiting_question()
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})
    status, data = web.api("/api/p/app")
    assert status == 200 and "unknown state 'nowhere'" in data["project"]["error"]
    assert data["project"]["machine"] == {"kinds": [], "states": [], "commands": []}
    assert web.api(f"/api/p/app/{q}")[0] == 200


@pytest.mark.parametrize("path", ["/api/p/nope", "/api/p/app/99", "/api/p/app/x", "/api/nope"])
def test_addresses_that_name_nothing_are_not_found(h, web, path):
    assert web.api(path) == (404, NOTHING)


def test_a_project_name_with_dots_and_dashes_has_a_view(h, web):
    h.cli("new", "a.b-c_d")
    assert web.api("/api/p/a.b-c_d")[0] == 200


def test_home_leaves_out_a_project_removed_while_it_was_drawn(h, web, monkeypatch):
    h.cli("new", "gone")
    machine = Swarm.machine

    def vanishing(self, project):
        if project == "gone":
            raise SwarmError("no project named 'gone'")
        return machine(self, project)

    with monkeypatch.context() as m:
        m.setattr(Swarm, "machine", vanishing)
        status, data = web.api("/api/home")
    assert status == 200 and [p["project"] for p in data["projects"]] == ["app"]


def test_poll_returns_lines_after_a_number_and_the_attention_count(h, web):
    assert web.api("/api/poll") == (200, {"seq": 0, "lines": [], "attention": 0})
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}}))
    h.poke()
    second = web.api("/api/poll?after=0")[1]
    assert second["seq"] >= 1 and any("created in poke: something" in line for line in second["lines"])
    h.run()
    third = web.api(f"/api/poll?after={second['seq']}")[1]
    assert third["attention"] == 1 and any("stalled" in line for line in third["lines"])
    assert web.api(f"/api/poll?after={third['seq']}")[1]["lines"] == []
    assert len(web.api("/api/poll?after=soon")[1]["lines"]) == third["seq"]


def test_the_api_needs_a_session_when_there_is_a_token(h):
    with h.web(token="s3cret") as web:
        assert web.api("/api/home") == (401, {"error": "Sign in first."})


def test_an_error_in_a_view_is_a_json_500_and_the_server_keeps_serving(h, web, monkeypatch):
    def broken(self, project=None):
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(Swarm, "status", broken)
        assert web.api("/api/home") == (500, {"error": "boom"})
    assert web.api("/api/home")[0] == 200
