"""What the web UI's pages show."""

from __future__ import annotations

import sys

import pytest

from driver import LEAF, WAITS, Driver, poke_machine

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
