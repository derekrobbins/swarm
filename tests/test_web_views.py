"""What the web UI's pages show."""

from __future__ import annotations

import html
import re
import sys

import pytest

from driver import LEAF, WAITS, Driver, poke_machine
from swarm.app import Swarm
from swarm.errors import SwarmError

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


def test_home_lists_what_needs_attention_and_counts_each_projects_items(h, web):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    h.run()
    page = web.get("/")
    entry = page.text(f"att-app-{item}")
    assert "press the button" in entry and "http://x/1" in entry and "poke" in entry
    assert "0 under way · 1 resting · 0 finished" in page.text("project-app")
    assert "<title>(1) Swarm</title>" in page.html


def test_text_that_looks_like_markup_is_shown_as_typed(h, web):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke('<script>alert("x")</script> & more')
    h.run()
    page = web.get("/")
    assert "<script>alert" not in page.html
    assert '<script>alert("x")</script> & more' in page.text(f"att-app-{item}")


def test_home_names_a_project_whose_configuration_cannot_be_read(h, web):
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})
    assert "unknown state 'nowhere'" in web.get("/").text("attention")


def test_the_tree_nests_children_and_labels_each_item(h, web):
    item, q = h.waiting_question()
    page = web.get("/p/app")
    row = page.text(f"item-{q}")
    assert "Which <b>format</b>?" in row and "ask-operator" in row and "needs attention" in row
    assert row in page.text(f"item-{item}") and row in page.text("tree")
    assert "<b>format" not in page.html


def test_finished_top_level_items_are_collapsed(h, web):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    h.operator_merges(item)
    h.run()
    page = web.get("/p/app")
    assert "Finished (1)" in page.text("finished") and "Add a greeting" in page.text("finished")
    assert "Add a greeting" not in page.text("tree") and "<details open" not in page.html


def test_the_item_page_shows_facts_and_each_workers_run(h, web):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    page = web.get(f"/p/app/{item}")
    assert "say hello" in page.text("item") and "merge" in page.text("item")
    assert "Create hello.txt containing hi." in page.text("facts")
    history = page.text("history")
    assert "classify -> expand" in history and "say hello" in history     # a transition, and a run's inputs
    assert "<details open" not in page.html


def test_markup_in_a_fact_and_a_stall_reason_is_shown_as_typed_on_the_item_page(h, web):
    payload = '"><script>alert(1)</script>'
    h.write_project_machine(poke_machine({"steps": [{"action": "set_facts", "with": {"link": payload}}]}))
    item = h.poke()
    h.run()
    page = web.get(f"/p/app/{item}")
    assert payload in page.text("facts")
    assert h.item(item)["stalled"] and h.item(item)["stalled_reason"] in page.text("item")
    assert "<script>alert" not in page.html


def test_pages_still_answer_when_the_projects_configuration_cannot_be_read(h, web):
    item, q = h.waiting_question()
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})
    page = web.get("/p/app")
    assert page.status == 200 and "unknown state 'nowhere'" in page.text("error")
    assert "ask-operator" in page.text(f"item-{q}")
    assert web.get(f"/p/app/{q}").status == 200


@pytest.mark.parametrize("path", ["/p/nope", "/p/app/999", "/p/app/abc", "/p/app/1/extra"])
def test_addresses_that_name_nothing_are_not_found(h, web, path):
    assert web.get(path).status == 404


def test_a_project_name_with_dots_and_dashes_has_a_page(h, web):
    h.cli("new", "a.b-c_d")
    assert web.get("/p/a.b-c_d").status == 200


def test_the_board_has_one_column_per_state_in_the_machines_order(h, web):
    page = web.get("/p/app?view=board")
    assert re.findall(r'id="col-([^"]+)"', page.html) == list(h.machine["states"])
    assert "empty" in page.classes("col-classify") and "draggable" not in page.html
    assert "Board" in page.text("views") and "Board" in web.get("/p/app").text("views")


def test_every_unfinished_item_is_a_card_in_its_states_column(h, web):
    item, q = h.waiting_question()
    page = web.get("/p/app?view=board")
    column = page.text("col-ask-operator")
    assert "(1)" in column and f"#{q}" in column and f"↑ #{item}" in column and "needs attention" in column
    assert "empty" not in page.classes("col-ask-operator")
    assert page.text(f"item-{item}") in page.text("col-questions")


def test_a_terminal_states_column_shows_its_count_and_the_five_most_recent(h, web):
    for n in range(1, 8):
        h.cli("reject", h.ref(h.propose(f"request {n}")))
    column = web.get("/p/app?view=board").text("col-rejected")
    assert "(7)" in column and "request 7" in column and "request 3" in column and "request 2" not in column


def test_the_board_takes_its_columns_from_the_items_when_the_configuration_cannot_be_read(h, web):
    item, q = h.waiting_question()
    h.write_project_machine({"states": {"grill": {"next": ["nowhere"]}}})
    page = web.get("/p/app?view=board")
    assert page.status == 200 and f"#{q}" in page.text("col-ask-operator")


def test_poll_reports_what_was_recorded_since_and_how_much_needs_attention(h, web):
    first = web.json("/poll")
    assert first == {"seq": 0, "lines": [], "attention": 0}
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}}))
    h.poke()
    second = web.json("/poll?after=0")
    assert second["seq"] >= 1 and any("created in poke: something" in line for line in second["lines"])
    h.run()  # the item stalls
    third = web.json(f"/poll?after={second['seq']}")
    assert third["attention"] == 1 and any("stalled" in line for line in third["lines"])
    assert web.json(f"/poll?after={third['seq']}")["lines"] == []
    assert len(web.json("/poll?after=soon")["lines"]) == third["seq"]


def test_poll_after_a_number_the_server_has_not_reached_answers_the_servers_own(h, web):
    h.cli("propose", "app", "something")
    seq = web.json("/poll")["seq"]
    # A page rendered by an earlier swarm run can be ahead of this one's numbering.
    assert web.json(f"/poll?after={seq + 50}") == {"seq": seq, "lines": [], "attention": 0}


def test_pages_that_update_carry_a_hidden_notice_before_main(h):
    h.cli("propose", "app", "something")
    with h.web() as web:
        for path in ("/", "/p/app", "/p/app?view=board", "/p/app/1"):
            assert '<p id="notice" hidden></p>\n<main data-seq=' in web.get(path).html
    with h.web(token="s3cret") as web:
        assert 'id="notice"' not in web.get("/sign-in").html


def test_a_whole_question_is_shown_where_it_is_answered(h, web):
    text = "Which <b>format</b> should the export use, given that the partners read it by hand " \
           "& by script?\nSay why."
    item, q = h.waiting_question(text)
    shown = f"<pre>{html.escape(text)}</pre>"
    home = web.get("/")
    assert shown in home.html and " ".join(text.split()) in home.text(f"att-app-{q}")
    board = web.get("/p/app?view=board")
    assert shown in board.html and " ".join(text.split()) in board.text(f"item-{q}")
    assert "<b>format" not in home.html + board.html


def test_an_item_with_no_kind_or_impact_shows_neither(h, web):
    h.cli("propose", "app", "something")
    row = web.get("/p/app").text("item-1")
    assert "None" not in row and "impact" not in row


def test_line_breaks_in_a_stall_reason_and_an_event_are_kept(h, web):
    h.write_project_machine(poke_machine({"action": "set_facts", "with": {"link": "x"}}))
    item = h.poke()
    h.run()
    page = web.get(f"/p/app/{item}")
    assert '<span class="stalled lines">' in page.html and '<li class="lines">' in page.html
    assert "white-space: pre-wrap" in web.get("/static/app.css").html.split(".lines")[1].split("}")[0]


def test_home_leaves_out_a_project_removed_while_it_was_drawn(h, web, monkeypatch):
    h.cli("new", "gone")
    machine = Swarm.machine

    def vanishing(self, project):
        if project == "gone":
            raise SwarmError("no project named 'gone'")
        return machine(self, project)

    with monkeypatch.context() as m:
        m.setattr(Swarm, "machine", vanishing)
        page = web.get("/")
    assert page.status == 200 and page.has("project-app") and not page.has("project-gone")


def test_the_home_page_carries_the_activity_feed_as_typed(h, web):
    h.cli("propose", "app", "<i>quick</i> fix")
    page = web.get("/")
    assert "created in classify: <i>quick</i> fix" in page.text("activity") and "<i>quick" not in page.html


def test_the_page_loads_its_script_and_stylesheet_from_static(web):
    page = web.get("/")
    assert '<script src="/static/app.js" defer></script>' in page.html and 'name="viewport"' in page.html
    assert web.get("/static/app.js").headers["content-type"].startswith("text/javascript")
    assert web.get("/static/app.css").headers["content-type"].startswith("text/css")
    assert "prefers-color-scheme: dark" in web.get("/static/app.css").html


@pytest.mark.parametrize("path", ["/static/server.py", "/static/../server.py", "/static/%2e%2e/server.py", "/static/"])
def test_only_the_static_files_are_served_from_static(web, path):
    assert web.get(path).status == 404


def test_every_page_title_carries_the_attention_count_that_poll_reports(h, web):
    h.write_project_machine(poke_machine(WAITS))
    item = h.poke()
    h.run()
    assert web.json("/poll")["attention"] == 1
    assert "<title>(1) app</title>" in web.get("/p/app").html
    assert "<title>(1) app</title>" in web.get("/p/app?view=board").html
    assert f"<title>(1) #{item} " in web.get(f"/p/app/{item}").html


def test_a_page_says_which_activity_line_it_was_rendered_after(h, web):
    assert '<main data-seq="0">' in web.get("/").html
    h.cli("propose", "app", "something")
    seq = web.json("/poll")["seq"]
    assert seq >= 1
    for path in ("/", "/p/app", "/p/app/1"):
        assert f'<main data-seq="{seq}">' in web.get(path).html


def test_an_item_with_no_impact_has_an_impact_select_with_nothing_marked(h, web):
    h.cli("propose", "app", "something")
    html = web.get("/p/app/1").html
    select = html[html.index('<select name="impact">'):html.index("</select>")]
    assert "<option" in select and "selected" not in select
