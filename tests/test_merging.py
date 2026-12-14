"""Merging items' branches into their top-level item's integration branch."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from bench import Bench, git_module
from swarm.actions import MergeBranch
from swarm.items import ItemContext
from swarm.modules.contracts import VERSION_CONTROL
from swarm.working_copies import WorkingCopies

SETTINGS = {"merged": "merged", "conflicts": "conflicts"}


def _item_with_a_change(bench: Bench, git: Any, parent: int, name: str, root: Path) -> SimpleNamespace:
    """A child of `parent` whose leaf branch adds the file `name`, as MergeBranch sees it."""
    item = ItemContext(bench.db, bench.project, bench.create(name, parent=bench.row(parent)))
    copies = WorkingCopies(item, root)
    repository = bench.project.repository_path
    git.create_branch(repository, copies.leaf, "main")
    wc = str(root / f"make-{name}")
    git.create_working_copy(repository, wc, copies.leaf, True)
    (Path(wc) / name).write_text(name)
    git.commit(wc, f"add {name}")
    git.remove_working_copy(repository, wc)
    return SimpleNamespace(working_copies=copies, project=bench.project, db=bench.db, item=item)


def test_sibling_items_that_merge_at_the_same_moment_both_reach_the_integration_branch(tmp_path):
    git = git_module()
    bench = Bench(tmp_path, modules={VERSION_CONTROL: git})
    repository = bench.project.repository_path
    git.create_repository(repository)
    parent = bench.create("parent")
    root = tmp_path / "working-copies"
    first, second = (_item_with_a_change(bench, git, parent, name, root) for name in ("a.txt", "b.txt"))

    # The first merge keeps its scratch working copy of the integration branch until the
    # second merge has had its go (or a second has passed, should the second be made to wait).
    first_holding, second_tried = threading.Event(), threading.Event()
    remove = git.remove_working_copy

    def held_remove(repo: str, path: str) -> None:
        if "merge" in Path(path).name and threading.current_thread().name == "first":
            first_holding.set()
            second_tried.wait(timeout=1)
        remove(repo, path)

    git.remove_working_copy = held_remove
    errors: dict[str, BaseException] = {}

    def merge(t: SimpleNamespace, name: str) -> None:
        try:
            MergeBranch().run(t, SETTINGS)  # type: ignore[arg-type]
        except BaseException as e:
            errors[name] = e
        finally:
            if name == "second":
                second_tried.set()

    a = threading.Thread(target=merge, args=(first, "first"), name="first")
    a.start()
    assert first_holding.wait(timeout=10)
    b = threading.Thread(target=merge, args=(second, "second"), name="second")
    b.start()
    a.join(timeout=30)
    b.join(timeout=30)

    assert errors == {}
    assert all(bench.db.facts(t.item.id).get("merged") for t in (first, second))
    merged = git._git(repository, "ls-tree", "--name-only", first.working_copies.integration).stdout.split()
    assert {"a.txt", "b.txt"} <= set(merged)
