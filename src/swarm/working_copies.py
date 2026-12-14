"""An item's branches and working copies, and Swarm's commit and verification of a change.

Branches: `swarm/<top>` is a top-level item's integration branch, and `swarm/<top>-<item>`
holds one leaf's change until it is merged into it, each named by item numbers.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from swarm.environment import worker_environment
from swarm.errors import Stall
from swarm.facts import write_files
from swarm.items import ItemContext, item_label
from swarm.modules.contracts import VersionControl
from swarm.project import PROTECTED_DIR
from swarm.skills import WorkingCopyKind

MAX_DIFF = 20_000
MAX_OUTPUT = 10_000


class WorkerFailure(Exception):
    """The worker's attempt is discarded and counted as failed."""


def integration_branch(top_number: int) -> str:
    return f"swarm/{top_number}"


def leaf_branch(top_number: int, number: int) -> str:
    return f"swarm/{top_number}-{number}"


_integration_locks: dict[tuple[str, str], threading.RLock] = {}
_integration_locks_guard = threading.Lock()


def integration_lock(repository: str, branch: str) -> threading.RLock:
    """Held while Swarm creates or merges into an integration branch. Sibling items reach
    their merge at the same time, and a branch can be checked out in only one working copy;
    every item is worked on in the one orchestrator process, so a lock in it is enough."""
    with _integration_locks_guard:
        return _integration_locks.setdefault((repository, branch), threading.RLock())


def _protected(paths: list[str]) -> list[str]:
    return [p for p in paths if p == PROTECTED_DIR or p.startswith(PROTECTED_DIR + "/")]


def repository_working_copies(root: Path, repository_id: int) -> Path:
    """Where Swarm makes a repository's working copies."""
    return root / str(repository_id)


def remove_working_copies_under(vc: VersionControl, repository: str, root: Path, keep: Iterable[str] = ()) -> list[str]:
    """Remove the repository's working copies under root, except those in keep, through Version
    Control, so the repository keeps no record of them. Returns those it could not remove."""
    kept = {Path(k).resolve() for k in keep}
    failed = []
    for path in vc.list_working_copies(repository):
        resolved = Path(path).resolve()
        if root.resolve() not in resolved.parents or resolved in kept:
            continue
        try:
            vc.remove_working_copy(repository, path)
        except Exception:
            failed.append(path)
    return failed


class WorkingCopies:
    def __init__(self, item: ItemContext, root: Path):
        self.item = item
        self.project = item.project
        self.db = item.db
        self.vc = item.project.vc
        self.root = repository_working_copies(root, self.project.repository["id"])

    @property
    def integration(self) -> str:
        return integration_branch(self.item.top_number())

    @property
    def leaf(self) -> str:
        return leaf_branch(self.item.top_number(), self.item.number)

    def scratch_path(self, purpose: str) -> Path:
        return self.root / f"{purpose}{self.item.id}-{uuid.uuid4().hex[:8]}"

    def base_ref(self) -> str:
        """Read-only work sees the item's integration branch once it exists, else main."""
        integ = self.integration
        return integ if self.vc.branch_exists(self.project.repository_path, integ) else self.project.main_branch

    def integration_lock(self) -> threading.RLock:
        return integration_lock(self.project.repository_path, self.integration)

    def ensure_integration_branch(self) -> str:
        integ = self.integration
        with self.integration_lock():
            if not self.vc.branch_exists(self.project.repository_path, integ):
                self.vc.create_branch(self.project.repository_path, integ, self.project.main_branch)
        return integ

    def prepare(self, kind: WorkingCopyKind, write_facts: list[str]) -> Path | None:
        """A fresh working copy of the kind a skill asks for. `write_facts` name facts holding
        files to write into a branch working copy before the worker starts."""
        if kind == "none":
            return None
        vc, repository, leaf = self.vc, self.project.repository_path, self.leaf
        path = self.scratch_path("item")
        self.db.add_working_copy(self.project.repository["id"], self.item.id, str(path))
        if kind == "branch":
            integ = self.ensure_integration_branch()
            if not vc.branch_exists(repository, leaf):
                vc.create_branch(repository, leaf, integ)
            vc.create_working_copy(repository, str(path), leaf, True)
            facts = self.db.facts(self.item.id)
            for fact in write_facts:
                write_files(path, facts.get(fact) or [])
        elif kind == "item" and vc.branch_exists(repository, leaf):
            vc.create_working_copy(repository, str(path), leaf, False)
        else:
            vc.create_working_copy(repository, str(path), self.base_ref(), False)
        return path

    def discard(self, kind: WorkingCopyKind, path: Path | None, failed: bool) -> None:
        if path is None:
            return
        self.vc.remove_working_copy(self.project.repository_path, str(path))
        self.db.remove_working_copy(str(path))
        if failed and kind == "branch":
            # A dead implementation worker's half-finished edits are never built on.
            self.vc.delete_branch(self.project.repository_path, self.leaf)

    def commit(self, path: Path, skill_name: str) -> None:
        """Swarm, not the worker, commits a branch working copy; a change to the project's
        configuration is refused as the worker's failure."""
        vc, repository = self.vc, self.project.repository_path
        touched = _protected(vc.uncommitted_paths(str(path)))
        if touched:
            raise WorkerFailure(f"the change touches {', '.join(touched)}; workers may not change {PROTECTED_DIR}/")
        vc.commit(str(path), f"{item_label(self.item.row, 72)}\n\nSwarm item {self.item.number}, {skill_name}")
        touched = _protected(vc.changed_paths(repository, self.integration, self.leaf))
        if touched:
            raise WorkerFailure(f"the change touches {', '.join(touched)}; workers may not change {PROTECTED_DIR}/")

    def change(self) -> dict[str, Any]:
        """The paths and diff of the item's branch against its integration branch."""
        vc, repository = self.vc, self.project.repository_path
        if not vc.branch_exists(repository, self.leaf):
            raise Stall(f"there is no branch {self.leaf} with a change")
        paths = vc.changed_paths(repository, self.integration, self.leaf)
        return {"paths": paths, "diff": vc.diff(repository, self.integration, self.leaf)[:MAX_DIFF]}

    def verify_branch(self) -> dict[str, Any]:
        """Run the verification command in a fresh copy of the item's branch."""
        if not self.vc.branch_exists(self.project.repository_path, self.leaf):
            raise Stall(f"there is no branch {self.leaf} to verify")
        path = self.prepare("item", [])
        assert path is not None
        try:
            return self.verify(path)
        finally:
            self.discard("item", path, False)

    def verify(self, path: Path) -> dict[str, Any]:
        config = self.project.config
        command = config.verification
        if not command:
            raise Stall("no verification command is configured for this project; set `verification` in .swarm/config.yaml")
        prefix = self.project.sandbox_prefix(path, [], readable=[])  # the project's own command: no module's files
        args: list[str] | str
        if prefix:
            shell = ["cmd", "/c"] if sys.platform == "win32" else ["sh", "-c"]
            args = [*prefix, *shell, command]
        else:
            args = command
        try:
            proc = subprocess.run(
                args, cwd=path, shell=not prefix, capture_output=True, text=True,
                env=worker_environment(config.worker_environment),
                encoding="utf-8", errors="replace", timeout=config.limits.verification_timeout,
            )
        except subprocess.TimeoutExpired:
            return {"passed": False, "exit_code": None, "output": f"verification timed out: {command}"}
        output = (proc.stdout + proc.stderr)[-MAX_OUTPUT:]
        return {"passed": proc.returncode == 0, "exit_code": proc.returncode, "output": output}
