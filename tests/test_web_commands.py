"""The commands the web UI offers, and how it answers a command that is refused."""

from __future__ import annotations

import sys

import pytest

from driver import Driver, poke_machine
from swarm.app import Swarm

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


@pytest.fixture
def web(h):
    with h.web() as web:
        yield web


def test_a_project_is_created_and_an_item_proposed_from_the_pages(h, web):
    assert web.get("/").form("/projects") == {"name": "", "next": "/"}
    page = web.post("/projects", name="shop")
    assert page.status == 200 and page.has("tree")
    assert "text" in page.form("/p/shop/command/propose")
    assert "text" in page.form("/p/shop/command/research")      # one composer offers every create command
    web.post("/p/shop/command/propose", text="add a cart", next="/p/shop")
    assert [i["request"] for i in h.items("shop")] == ["add a cart"]

def test_a_waiting_question_is_answered_from_the_home_page_by_option(h, web):
    item, q = h.waiting_question()
    form = web.get("/").form(f"/p/app/{q}/command/answer")
    html = web.get("/").html
    assert '<textarea name="text"' in html and '<input type="text" name="text"' not in html
    assert form["next"] == "/" and "plain text" in web.get("/").text(f"att-app-{q}")
    assert web.post(f"/p/app/{q}/command/answer", option="2", next="/").status == 200
    assert h.history(q)["facts"]["answer"] == "json"

def test_an_answer_in_the_operators_own_words_is_recorded_exactly(h, web):
    item, q = h.waiting_question()
    # A browser sends a line break as \r\n, and sends the chosen radio along with the text.
    web.post(f"/p/app/{q}/command/answer", text="--naïve — use both\r\nand say why", option="1")
    assert h.history(q)["facts"]["answer"] == "--naïve — use both\nand say why"

def test_any_machines_commands_become_forms_and_buttons(h, web):
    h.write_project_machine({
        "facts": {"ok": {"type": "boolean"}},
        "commands": {"poke": {"help": "poke it", "create": {"state": "poke"}},
                     "decide": {"help": "decide it", "set": {"fact": "ok", "states": ["poke"]}},
                     "bin": {"help": "bin it", "move": {"state": "binned"}}},
        "states": {"poke": {"action": "wait", "next": ["poked"], "requires": [{"no_fact": "ok"}]},
                   "poked": {"requires": [{"has_fact": "ok"}]}, "binned": {"requires": [{"no_fact": "ok"}]}},
    })
    web.post("/p/app/command/poke", text="first")
    web.post("/p/app/command/poke", text="second")
    h.run()
    page = web.get("/p/app/1")
    assert 'value="yes"' in page.html and 'value="no"' in page.html
    web.post("/p/app/1/command/decide", text="yes")
    web.post("/p/app/2/command/bin")
    h.run()
    assert h.item(1)["state"] == "poked" and h.history(1)["facts"]["ok"] is True
    assert h.item(2)["state"] == "binned"
    with pytest.raises(KeyError):
        web.get("/p/app/2").form("/p/app/2/command/bin")      # a finished item offers no move

def test_a_stalled_item_is_retried_and_an_impact_is_overridden(h, web):
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}}))
    item = h.poke()
    h.run()
    assert h.item(item)["stalled"]
    web.post(f"/p/app/{item}/retry")
    assert not h.item(item)["stalled"]
    web.post(f"/p/app/{item}/impact", impact="5")
    assert h.item(item)["impact"] == 5
    for impact in ("9", "high"):
        page = web.post(f"/p/app/{item}/impact", impact=impact, next=f"/p/app/{item}")
        assert page.status == 400 and page.text("error") and page.has("history")

def test_a_stale_form_is_refused_with_the_reason_and_the_page(h, web):
    item, q = h.waiting_question()
    h.answer(q, option=1)
    h.run()
    page = web.post(f"/p/app/{q}/command/answer", option="2", next=f"/p/app/{q}")
    assert page.status == 400 and "not waiting for 'answer'" in page.text("error") and page.has("history")
    assert h.history(q)["facts"]["answer"] == "plain text"

def test_a_post_from_another_origin_changes_nothing(h, web):
    assert web.post("/projects", headers={"Origin": "http://evil.example"}, name="shop").status == 403
    assert [p["project"] for p in h.status()] == ["app"]

def test_a_project_is_removed_only_when_its_name_is_typed_and_no_worker_is_on_it(h, web):
    item = h.propose()
    page = web.post("/p/app/remove", confirm="ap", next="/p/app")
    assert page.status == 400 and page.text("error") == "Type app to confirm; nothing was removed"
    swarm = Swarm()
    assert swarm.db.claim(swarm.item_row(f"app#{item}")["id"], "a worker")
    page = web.post("/p/app/remove", confirm="app", next="/p/app")
    assert page.status == 400 and page.text("error") == (
        f"Workers are on #{item}. Remove app here once they finish, or stop swarm run and use: swarm remove app")
    swarm.db.release(swarm.item_row(f"app#{item}")["id"])
    swarm.close()
    assert web.post("/p/app/remove", confirm="app").has("projects")
    assert h.status() == [] and h.project_folder().exists()

def test_the_removal_form_says_what_removal_deletes(h, web):
    h.propose()
    page = web.get("/p/app")
    assert (f"This deletes project app, its 1 items and their history, and will keep its folder "
            f"{h.project_folder()}.") in page.text("settings")
    assert "<details open" not in page.html and web.get("/p/app?view=board").has("settings")


def test_removing_a_project_deletes_its_folder_only_when_asked(h, web):
    assert web.post("/p/app/remove", confirm="ap", delete_folder="yes").status == 400
    assert h.project_folder().exists() and [p["project"] for p in h.status()] == ["app"]
    web.post("/p/app/remove", confirm="app", delete_folder="yes")
    assert not h.project_folder().exists()


def test_an_error_from_a_command_is_a_500_page_even_when_it_is_a_connection_error(h, web, monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("no route")

    with monkeypatch.context() as m:
        m.setattr(Swarm, "command", refuse)
        page = web.post("/p/app/command/propose", text="x")
    assert page.status == 500 and "ConnectionRefusedError: no route" in page.html
    assert web.get("/").status == 200


def test_a_post_without_the_session_changes_nothing(h):
    with h.web(token="s3cret") as web:
        assert web.post("/p/app/command/propose", text="sneaky").status == 401
        assert h.items() == []


@pytest.mark.parametrize("next", ["http://evil.example/", "//evil.example/x", "/\\evil.example", "elsewhere", ""])
def test_a_next_that_is_not_a_local_path_is_never_followed(h, web, next):
    page = web.post("/p/app/command/propose", text="add a cart", next=next)
    assert page.status == 200 and page.has("tree")
    page = web.post("/p/app/command/propose", text="", next=next)
    assert page.status == 400 and page.text("error") and page.has("tree")


def test_a_refusal_renders_the_page_the_form_was_on(h, web):
    page = web.post("/p/app/command/propose", text=" ", next="/p/app?view=board")
    assert page.status == 400 and page.text("error") == "say what the item is" and page.has("board")


def test_after_a_refusal_the_pages_forms_carry_the_servers_own_next(h, web):
    page = web.post("/p/app/command/propose", text="", next='/p/app"><script>x</script>')
    assert page.status == 400 and "<script>" not in page.html
    assert page.form("/p/app/command/propose")["next"] == "/p/app"


def test_a_command_on_a_project_or_item_that_is_not_there_is_not_found(h, web):
    assert web.post("/p/nope/command/propose", text="x").status == 404
    assert web.post("/p/app/command/propose/extra", text="x").status == 404
    assert web.post("/p/app/99/retry").status == 400
