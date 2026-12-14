"""Item numbers: each project numbers its own items from 1, and only the number leaves Swarm."""

from __future__ import annotations

import json
import sqlite3
import sys

import pytest

from harness import LEAF, Harness
from swarm.db import Db

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Harness:
    h = Harness(tmp_path, monkeypatch)
    h.script.write(LEAF)
    return h


# Numbering


def test_each_project_numbers_its_items_from_1(h):
    h.new("a")
    h.new("b")
    assert h.propose(project="a") == 1
    assert h.propose(project="b") == 1
    assert h.propose(project="a") == 2


def test_children_take_the_next_number_in_their_projects_one_sequence(tmp_path):
    db = Db(tmp_path / "swarm.db")
    a = db.add_project("a", "/a", "/a", "main")
    b = db.add_project("b", "/b", "/b", "main")
    top = db.add_item(a, "x", "s")
    db.add_item(b, "y", "s")
    child = db.add_item(a, "z", "s", parent_id=top, depth=1)
    numbers = [row["number"] for i in (top, child) if (row := db.item(i)) is not None]
    assert numbers == [1, 2]
    row = db.item_by_number(b, 1)
    assert row is not None and row["request"] == "y"
    assert db.item_by_number(a, 3) is None


def test_a_db_made_before_item_numbers_is_refused(h):
    db_file = h.home / "data" / "swarm.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, project_id INTEGER)")
    conn.commit()
    conn.close()
    out = h.cli("status", expect=1)
    assert f"{db_file} was made by an older Swarm" in out and "delete it to start afresh" in out


# Naming items


def test_an_item_is_named_by_its_project_and_number(h):
    h.new("a")
    h.new("b")
    h.propose(project="a")
    h.propose("other", project="b")
    assert h.history(1, project="b")["item"] == {"project": "b", "number": 1, "title": None, "request": "other", "state": "classify"}
    assert "no item a#5" in h.cli("history", "a#5", expect=1)
    assert "no project named 'c'" in h.cli("history", "c#1", expect=1)
    assert "item b#1 is not stalled" in h.cli("retry", "b#1", expect=1)


def test_a_bare_number_names_an_item_of_the_project_whose_folder_you_are_in(h, monkeypatch):
    h.new("a")
    folder = h.new("b")
    h.propose(project="a")
    h.propose("other", project="b")
    (folder / "src").mkdir()
    monkeypatch.chdir(folder / "src")
    for ref in ("1", "#1"):
        assert json.loads(h.cli("history", ref, "--json"))["item"]["request"] == "other"


def test_a_bare_number_outside_every_project_folder_says_how_to_name_the_item(h, monkeypatch):
    h.new("a")
    h.propose(project="a")
    monkeypatch.chdir(h.tmp)
    assert "name the item as <project>#<number>; '1' only names" in h.cli("history", "1", expect=1)


@pytest.mark.parametrize("ref", ["a#", "a#x", "a#0", "a#-1", "#", "a#99999999999999999999999"])
def test_a_malformed_reference_is_refused(h, ref):
    h.new("a")
    assert f"{ref!r} is not an item" in h.cli("history", ref, expect=1)


def test_status_shows_numbers_and_a_reply_names_the_project(h):
    h.new("a")
    h.propose(project="a")
    (item,) = h.items("a")
    assert item["number"] == 1 and "id" not in item and item["parent_number"] is None
    assert "  #1 [classify]" in h.cli("status")
    assert "Created item a#2" in h.cli("propose", "a", "another")


def test_a_project_name_of_only_digits_is_refused(h):
    assert "a project name may not be only digits" in h.cli("new", "42", expect=1)


# What leaves Swarm


def test_branches_and_commits_are_named_by_the_item_number(h):
    h.occupy_first_ids()
    h.new()
    item = h.propose()
    h.run()
    assert item == 1 and h.item(item)["state"] == "merge"
    log = h.git("log", "--format=%B", "swarm/1")
    assert "Swarm item 1, code" in log and "Merge item 1:" in log


def test_a_mirrored_item_carries_its_number(h):
    h.occupy_first_ids()
    h.write_central(modules={"issue_tracking": {"module": "fake-mirror"}})
    h.new(verification=PASS)
    item = h.propose()
    issue = json.loads(h.mirror_state.read_text())["issues"]["issues-1"]["item"]
    assert item == 1 and issue["number"] == 1 and issue["parent_number"] is None and "id" not in issue
