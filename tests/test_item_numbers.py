"""Item numbers: each project numbers its own items from 1, and only the number leaves Swarm."""

from __future__ import annotations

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
