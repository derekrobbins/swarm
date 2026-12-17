"""What the web UI's JSON views carry, and the commands it takes as JSON."""

from __future__ import annotations

import json
import re
import sys

import httpx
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
    assert str(h.project_folder()) in data["removal_notice"] and "keep its folder" in data["removal_notice"]
    assert str(h.project_folder()) in data["removal_notice_deleting"]
    assert "delete its folder" in data["removal_notice_deleting"]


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
    assert next(i for i in data["project"]["items"] if i["number"] == q)["state"] == "ask-operator"
    assert web.api(f"/api/p/app/{q}")[0] == 200


@pytest.mark.parametrize("path", ["/api/p/nope", "/api/p/app/99", "/api/p/app/x", "/api/p/app/1/extra", "/api/nope"])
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


def test_a_lookup_or_value_error_from_inside_swarm_is_a_500_not_a_404_or_400(h, web, monkeypatch):
    def lookup(self, project=None):
        raise KeyError("state")

    def value(*args, **kwargs):
        raise ValueError("bad state")

    with monkeypatch.context() as m:
        m.setattr(Swarm, "status", lookup)
        assert web.api("/api/p/app") == (500, {"error": "'state'"})
    with monkeypatch.context() as m:
        m.setattr(Swarm, "command", value)
        assert web.send("/api/p/app/command/propose", {"text": "x"}) == (500, {"error": "bad state"})


# What the views carry, beyond the shape above: each text as it was typed, for the page to show.

def test_the_item_view_carries_its_request_and_its_history_oldest_first(h, web):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    data = web.api(f"/api/p/app/{item}")[1]
    assert data["entry"]["request"] == "say hello" and data["history"]["item"]["request"] == "say hello"
    assert "say hello" in json.dumps(data["history"]["events"])                  # a run's inputs
    moves = [(e["from"], e["to"]) for e in data["history"]["events"] if e["type"] == "transition"]
    # The JSON lists the history oldest first; the page shows it newest first.
    assert moves.index((None, "classify")) < moves.index(("classify", "expand")) < moves.index(("expand", "grill-arch"))
    times = [e["at"] for e in data["history"]["events"]]
    assert times == sorted(times) and all(re.fullmatch(r"\d{4}-\d\d-\d\dT\S+", t) for t in times)


def test_a_question_and_its_parent_are_carried_with_their_titles(h, web):
    text = "Which <b>format</b> should the export use, given that the partners read it by hand " \
           "& by script?\nSay why."
    item, q = h.waiting_question(text)
    data = web.api(f"/api/p/app/{q}")[1]
    assert data["entry"]["request"] == text and data["entry"]["parent_number"] == item
    assert data["entry"]["awaiting"]["choices"] == ["plain text", "json"]
    assert data["entry"]["awaiting"]["shows"]["recommended"] == "plain text"
    titles = {i["number"]: i["title"] for i in data["project"]["items"]}
    assert titles[item] == "Add a greeting"
    parent = web.api(f"/api/p/app/{item}")[1]
    assert q in parent["history"]["children"]
    entry = next(i for i in parent["project"]["items"] if i["number"] == q)
    assert entry["state"] == "ask-operator" and entry["parent_number"] == item


def test_markup_and_line_breaks_are_carried_as_typed(h, web):
    payload = '"><script>alert(1)</script>\nsecond line'
    h.write_project_machine(poke_machine({"steps": [{"action": "set_facts", "with": {"link": payload}}]}))
    item = h.poke('<script>alert("x")</script> & more')
    h.run()
    data = web.api(f"/api/p/app/{item}")[1]
    assert data["history"]["facts"]["link"] == payload and data["entry"]["title"] == '<script>alert("x")</script> & more'
    assert data["entry"]["stalled"] and data["entry"]["stalled_reason"] == h.item(item)["stalled_reason"]
    assert data["entry"]["stalled_reason"] in json.dumps(web.api("/api/home")[1])


def test_the_activity_feed_is_carried_as_typed(h, web):
    h.cli("propose", "app", "<i>quick</i> fix")
    assert any("created in classify: <i>quick</i> fix" in line for line in web.api("/api/home")[1]["lines"])


def test_every_view_carries_the_poll_number_and_attention_it_was_built_after(h, web):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    h.run()
    poll = web.api("/api/poll")[1]
    assert poll["seq"] >= 1 and poll["attention"] == 1
    for path in ("/api/home", "/api/p/app", f"/api/p/app/{item}"):
        data = web.api(path)[1]
        assert (data["seq"], data["attention"]) == (poll["seq"], poll["attention"]), path


def test_the_machine_marks_its_terminal_states_for_the_board(h, web):
    states = web.api("/api/p/app")[1]["project"]["machine"]["states"]
    assert any(s["terminal"] for s in states) and not next(s for s in states if s["name"] == "classify")["terminal"]


def test_poll_after_a_number_the_server_has_not_reached_answers_the_servers_own(h, web):
    h.cli("propose", "app", "something")
    seq = web.api("/api/poll")[1]["seq"]
    # A page loaded from an earlier swarm run can be ahead of this one's numbering.
    assert web.api(f"/api/poll?after={seq + 50}") == (200, {"seq": seq, "lines": [], "attention": 0})


def test_poll_needs_the_session_when_there_is_a_token(h):
    with h.web(token="s3cret") as web:
        assert web.api("/api/poll") == (401, {"error": "Sign in first."})
        web.send("/api/sign-in", {"token": "s3cret"})
        assert web.api("/api/poll")[0] == 200


# Commands: each a JSON POST that answers {"ok": true} or {"error": ...}.

def test_a_project_is_created_and_an_item_proposed(h, web):
    assert web.send("/api/projects", {"name": "shop"}) == (200, {"ok": True, "name": "shop"})
    commands = [c["name"] for c in web.api("/api/p/shop")[1]["project"]["machine"]["commands"]]
    assert "propose" in commands and "research" in commands
    assert web.send("/api/p/shop/command/propose", {"text": "add a cart"}) == (200, {"ok": True, "created": "shop#1"})
    assert [i["request"] for i in h.items("shop")] == ["add a cart"]


def test_a_project_name_that_is_refused_says_why(h, web):
    status, data = web.send("/api/projects", {"name": "app"})
    assert status == 400 and "already registered" in data["error"]
    assert web.send("/api/projects", {"name": ["x"]})[0] == 400


def test_a_waiting_question_is_answered_by_option(h, web):
    item, q = h.waiting_question()
    assert web.send(f"/api/p/app/{q}/command/answer", {"option": 2}) == (200, {"ok": True, "set": "answer", "item": f"app#{q}"})
    assert h.history(q)["facts"]["answer"] == "json"


def test_an_answer_in_the_operators_own_words_is_recorded_exactly(h, web):
    item, q = h.waiting_question()
    # The operator's words win over the option the page also sends.
    assert web.send(f"/api/p/app/{q}/command/answer", {"text": "--naïve — use both\nand say why", "option": 1})[0] == 200
    assert h.history(q)["facts"]["answer"] == "--naïve — use both\nand say why"


def test_blank_words_leave_the_option_to_answer(h, web):
    item, q = h.waiting_question()
    assert web.send(f"/api/p/app/{q}/command/answer", {"text": "  ", "option": 2})[0] == 200
    assert h.history(q)["facts"]["answer"] == "json"


def test_any_machines_commands_are_offered_and_run(h, web):
    h.write_project_machine({
        "facts": {"ok": {"type": "boolean"}},
        "commands": {"poke": {"help": "poke it", "create": {"state": "poke"}},
                     "decide": {"help": "decide it", "set": {"fact": "ok", "states": ["poke"]}},
                     "bin": {"help": "bin it", "move": {"state": "binned"}}},
        "states": {"poke": {"action": "wait", "next": ["poked"], "requires": [{"no_fact": "ok"}]},
                   "poked": {"requires": [{"has_fact": "ok"}]}, "binned": {"requires": [{"no_fact": "ok"}]}},
    })
    commands = {c["name"] for c in web.api("/api/p/app")[1]["project"]["machine"]["commands"]}
    assert {"poke", "decide", "bin"} <= commands
    assert web.send("/api/p/app/command/poke", {"text": "first"})[1]["created"] == "app#1"
    assert web.send("/api/p/app/command/poke", {"text": "second"})[1]["created"] == "app#2"
    h.run()
    assert web.api("/api/p/app/1")[1]["entry"]["awaiting"]["yes_no"]
    assert web.send("/api/p/app/1/command/decide", {"text": "yes"}) == (200, {"ok": True, "set": "ok", "item": "app#1"})
    assert web.send("/api/p/app/2/command/bin", {}) == (200, {"ok": True, "moved": ["app#2"], "state": "binned"})
    h.run()
    assert h.item(1)["state"] == "poked" and h.history(1)["facts"]["ok"] is True
    assert h.item(2)["state"] == "binned"
    events = h.history(2)["events"]
    # A finished item does not move: the facade answers that it moved nothing, as on the command line.
    assert web.send("/api/p/app/2/command/bin", {}) == (200, {"ok": True, "moved": [], "state": "binned"})
    assert h.item(2)["state"] == "binned" and h.history(2)["events"] == events


def test_a_stalled_item_is_retried_and_an_impact_is_overridden(h, web):
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}}))
    item = h.poke()
    h.run()
    assert h.item(item)["stalled"]
    assert web.send(f"/api/p/app/{item}/retry", {}) == (200, {"ok": True})
    assert not h.item(item)["stalled"]
    assert web.send(f"/api/p/app/{item}/impact", {"impact": 5}) == (200, {"ok": True})
    assert h.item(item)["impact"] == 5
    for impact in ("x", 0, 6, 2.5, True, None):
        status, data = web.send(f"/api/p/app/{item}/impact", {"impact": impact})
        assert status == 400 and data["error"], impact
    assert web.send(f"/api/p/app/{item}/impact", {})[0] == 400
    assert h.item(item)["impact"] == 5


def test_a_field_of_the_wrong_type_is_refused(h, web):
    item, q = h.waiting_question()
    for body in ({"option": "a"}, {"option": 1.5}, {"option": True}, {"text": 3}):
        status, data = web.send(f"/api/p/app/{q}/command/answer", body)
        assert status == 400 and data["error"], body
    assert web.send("/api/p/app/command/propose", {"text": ["x"]})[0] == 400
    assert web.send("/api/p/app/remove", {"confirm": "app", "delete_folder": "yes"})[0] == 400
    assert web.send("/api/p/app/remove", {"confirm": 1})[0] == 400
    assert "answer" not in h.history(q)["facts"] and [p["project"] for p in h.status()] == ["app"]


@pytest.mark.parametrize("body", [b"{", b"[1]", b'"x"', b"\xff", b"", b"[" * 200000 + b"]" * 200000],
                         ids=["open", "list", "string", "not-utf8", "empty", "too-deep"])
def test_a_body_that_is_not_a_json_object_is_refused(h, web, body):
    r = httpx.post(f"{web.url}/api/p/app/command/propose", content=body,
                   headers={"Origin": web.url, "Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]
    assert h.items() == []


def test_a_command_sent_as_a_form_is_refused(h, web):
    for content_type in ("application/x-www-form-urlencoded", "text/plain", None):
        headers = {"Origin": web.url, **({"Content-Type": content_type} if content_type else {})}
        r = httpx.post(f"{web.url}/api/p/app/command/propose", content=b"text=x", headers=headers)
        assert (r.status_code, r.json()) == (415, {"error": "Send JSON."})
    assert h.items() == []


def test_a_stale_answer_is_refused_with_the_reason(h, web):
    item, q = h.waiting_question()
    h.answer(q, option=1)
    h.run()
    status, data = web.send(f"/api/p/app/{q}/command/answer", {"option": 2})
    assert status == 400 and "not waiting for 'answer'" in data["error"]
    assert h.history(q)["facts"]["answer"] == "plain text"


def test_a_blank_proposal_is_refused_with_the_reason(h, web):
    assert web.send("/api/p/app/command/propose", {"text": " "}) == (400, {"error": "say what the item is"})


def test_a_project_is_removed_only_when_its_name_is_typed_and_no_worker_is_on_it(h, web):
    item = h.propose()
    assert web.send("/api/p/app/remove", {"confirm": "ap"}) == (400, {"error": "Type app to confirm; nothing was removed"})
    swarm = Swarm()
    assert swarm.db.claim(swarm.item_row(f"app#{item}")["id"], "a worker")
    assert web.send("/api/p/app/remove", {"confirm": "app"}) == (400, {"error": (
        f"Workers are on #{item}. Remove app here once they finish, or stop swarm run and use: swarm remove app")})
    swarm.db.release(swarm.item_row(f"app#{item}")["id"])
    swarm.close()
    assert web.send("/api/p/app/remove", {"confirm": "app"}) == (200, {"ok": True})
    assert h.status() == [] and h.project_folder().exists()


def test_the_project_view_says_what_removal_deletes(h, web):
    h.propose()
    assert web.api("/api/p/app")[1]["removal_notice"] == (
        f"This deletes project app, its 1 items and their history, and will keep its folder {h.project_folder()}.")


def test_removing_a_project_deletes_its_folder_only_when_asked(h, web):
    assert web.send("/api/p/app/remove", {"confirm": "ap", "delete_folder": True})[0] == 400
    assert h.project_folder().exists() and [p["project"] for p in h.status()] == ["app"]
    assert web.send("/api/p/app/remove", {"confirm": "app", "delete_folder": True}) == (200, {"ok": True})
    assert not h.project_folder().exists()


def test_an_error_from_a_command_is_a_500_even_when_it_is_a_connection_error(h, web, monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("no route")

    with monkeypatch.context() as m:
        m.setattr(Swarm, "command", refuse)
        assert web.send("/api/p/app/command/propose", {"text": "x"}) == (500, {"error": "no route"})
    assert web.api("/api/home")[0] == 200


def test_a_command_on_a_project_or_item_that_is_not_there_is_not_found(h, web):
    assert web.send("/api/p/nope/command/propose", {"text": "x"}) == (404, NOTHING)
    assert web.send("/api/p/nope/remove", {"confirm": "nope"}) == (404, NOTHING)
    assert web.send("/api/p/app/command/propose/extra", {"text": "x"}) == (404, NOTHING)
    assert web.send("/api/p/app/1/nope", {}) == (404, NOTHING)
    status, data = web.send("/api/p/app/99/retry", {})          # the facade refuses an item it does not have
    assert status == 400 and data["error"]
    assert h.items() == []


def test_a_body_too_large_is_refused(h, web):
    r = httpx.post(f"{web.url}/api/p/app/command/propose", content=b" " * (1024 * 1024 + 1),
                   headers={"Origin": web.url, "Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]
