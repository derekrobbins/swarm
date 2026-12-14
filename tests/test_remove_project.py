"""Removing a project from Swarm with `swarm remove`."""

from __future__ import annotations

import io
import os
import sys

import pytest

from harness import LEAF, Harness


@pytest.fixture
def h(tmp_path, monkeypatch) -> Harness:
    h = Harness(tmp_path, monkeypatch)
    h.script.write(LEAF)
    return h


def test_a_removed_project_and_its_items_are_gone(h):
    h.new()
    item = h.propose()
    h.run()

    assert "Removed project app" in h.cli("remove", "app", "--yes")

    assert h.status() == []
    assert "no project named 'app'" in h.cli("history", h.ref(item), expect=1)
    assert "no project named 'app'" in h.cli("status", "app", expect=1)


def test_removing_a_project_keeps_its_folder_but_deletes_swarms_working_copies_and_run_files(h):
    folder = h.new()
    h.propose()
    h.run()
    runs = h.home / "data" / "runs"
    assert any(runs.iterdir())
    # A crashed orchestrator left a working copy behind.
    stray = h.home / "data" / "working-copies" / "1" / "item1-dead"
    h.git("worktree", "add", "-q", "--detach", str(stray), "main")

    out = h.cli("remove", "app", "--yes")

    assert f"kept {folder}" in out
    assert (folder / "AGENTS.md").exists()
    assert not stray.exists()
    assert "dead" not in h.git("worktree", "list")
    assert not any(runs.iterdir())


def test_with_delete_folder_the_folder_is_deleted_too_and_the_name_can_be_used_again(h):
    folder = h.new()
    h.propose()
    h.run()

    assert f"deleted {folder}" in h.cli("remove", "app", "--yes", "--delete-folder")

    assert not folder.exists()
    h.new()
    assert [p["project"] for p in h.status()] == ["app"]
    assert h.items() == []


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs a directory the user cannot delete from")
def test_a_folder_that_cannot_be_deleted_is_reported_after_the_project_is_removed(h):
    folder = h.new()
    locked = folder / "locked"
    locked.mkdir()
    (locked / "file").write_text("x")
    locked.chmod(0o500)
    try:
        out = h.cli("remove", "app", "--yes", "--delete-folder", expect=1)
    finally:
        locked.chmod(0o700)

    assert f"removed project 'app', but could not delete: {folder}" in out
    assert h.status() == []


def test_a_project_that_is_not_registered_cannot_be_removed(h):
    assert "no project named 'nope'" in h.cli("remove", "nope", "--yes", expect=1)


def test_a_project_with_an_item_a_worker_is_on_is_not_removed(h):
    from swarm.app import Swarm

    folder = h.new()
    item = h.propose()
    running = Swarm()
    assert running.db.claim(item, "orchestrator")
    running.close()

    assert "stop `swarm run`" in h.cli("remove", "app", "--yes", "--delete-folder", expect=1)

    assert h.item(item)["state"] == "classify"
    assert folder.exists()


def test_removing_a_project_leaves_other_projects_as_they_were(h):
    runs = h.home / "data" / "runs"
    h.new("other")
    kept = h.propose(project="other")
    h.run()
    other_runs = set(runs.iterdir())
    assert other_runs
    h.new("app")
    h.propose(project="app")
    h.run()
    before = h.history(kept, project="other")

    h.cli("remove", "app", "--yes", "--delete-folder")

    assert [p["project"] for p in h.status()] == ["other"]
    assert h.history(kept, project="other") == before
    assert h.project_folder("other").exists()
    assert set(runs.iterdir()) == other_runs
    h.operator_merges(kept, project="other")
    h.run()
    assert h.item(kept, "other")["state"] == "done"


@pytest.mark.parametrize("typed", ["", "ap\n", "no\n"])
def test_without_yes_nothing_is_removed_unless_the_operator_types_the_projects_name(h, monkeypatch, typed):
    folder = h.new()
    item = h.propose()
    monkeypatch.setattr("sys.stdin", io.StringIO(typed))

    assert "nothing removed" in h.cli("remove", "app", "--delete-folder", expect=1)

    assert h.item(item)["state"] == "classify"
    assert folder.exists()


def test_the_operator_confirms_by_typing_the_projects_name(h, monkeypatch):
    folder = h.new()
    monkeypatch.setattr("sys.stdin", io.StringIO("app\n"))

    out = h.cli("remove", "app", "--delete-folder")

    assert f"delete its folder {folder}" in out
    assert h.status() == []
    assert not folder.exists()
