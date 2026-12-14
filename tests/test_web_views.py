"""What the web UI's pages show."""

from __future__ import annotations

import sys

import pytest

from driver import WAITS, Driver, poke_machine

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
