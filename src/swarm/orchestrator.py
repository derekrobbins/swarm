"""The orchestrator: one foreground process that serves every registered project.

It picks resting items highest impact first, then closest to a terminal state, then
oldest; skips claimed, stalled and resting items; and runs one transition per item, with
each model server taking one worker at a time. Waiting (for blockers, children or the
operator) is part of the state machine, not of the orchestrator.

While it runs it prints what Swarm records about items, as it is recorded (see activity.py).
"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from swarm.activity import Activity
from swarm.engine import Transition
from swarm.items import Lifecycle, effective_impact
from swarm.project import ProjectContext
from swarm.workers import first_servers
from swarm.errors import SwarmError
from swarm.machine import distance_to_end

if TYPE_CHECKING:
    from swarm.app import Swarm

UNRATED_IMPACT = 3  # an item without an impact yet (not classified, or never classified) ranks mid-range
SWEEP_EVERY = 30.0


class Orchestrator:
    def __init__(self, swarm: Swarm):
        self.swarm = swarm
        self.db = swarm.db
        self.running: dict[int, threading.Thread] = {}
        self._wake = threading.Event()
        self._last_sweep = 0.0
        self.activity = Activity(self.db)
        self._skipped: dict[str, str] = {}  # why each unreadable project was last skipped, so it is said once

    def run(self, until_idle: bool = False) -> None:
        contexts = self.startup()
        if not contexts and until_idle:
            return
        names = [c.row["name"] for c in contexts.values()]
        _say(f"Swarm is running for {len(names)} project{'' if len(names) == 1 else 's'}{': ' if names else ''}{', '.join(names)}."
             + ("" if until_idle else " Stop it with Ctrl+C."))
        try:
            while True:
                self.reap()
                dispatched = self.dispatch(until_idle)
                self.report()
                if time.monotonic() - self._last_sweep > SWEEP_EVERY:
                    self.sweep()
                if until_idle and not self.running and not dispatched:
                    break
                self._wake.wait(0.25 if not until_idle else 0.05)
                self._wake.clear()
        finally:
            for t in list(self.running.values()):
                t.join()
            self.reap()
            self.sweep()
            self.report()
        _say("Nothing left to pick up.")

    def report(self) -> None:
        """Print what has been recorded about items since the last report."""
        for line in self.activity.new():
            _say(line)

    def startup(self) -> dict[int, ProjectContext]:
        """Release leftover claims, refuse bad modules or configuration, and clear leftover working copies."""
        self.db.release_all_claims()
        self.db.wake_all()
        contexts = {}
        for p in self.db.projects():
            try:
                project = self.swarm.checked_project(p["id"])
                project.sandbox()
                contexts[p["id"]] = project
            except SwarmError as e:
                raise SwarmError(f"project {p['name']!r}: {e}") from e
        self.sweep(contexts)
        return contexts

    def sweep(self, contexts: dict[int, ProjectContext] | None = None) -> None:
        """Remove every working copy with no live claim, including any left by a crash."""
        self._last_sweep = time.monotonic()
        root = self.swarm.paths.working_copies_dir
        for wc in self.db.working_copies():
            if wc["claim"] is None:
                self._remove(wc["location"], wc["repository_id"], wc["path"])
        for p in self.db.projects():
            project = (contexts or {}).get(p["id"])
            try:
                project = project or self.swarm.project(p["id"])
                vc = project.vc
                known = {w["path"] for w in self.db.working_copies()}
                for path in vc.list_working_copies(project.repository_path):
                    resolved = Path(path).resolve()
                    if root.resolve() in resolved.parents and str(path) not in known and not any(
                        Path(k).resolve() == resolved for k in known
                    ):
                        vc.remove_working_copy(project.repository_path, path)
            except Exception:
                continue

    def _remove(self, repository: str, repository_id: int, path: str) -> None:
        for p in self.db.projects():
            if self.db.repository(p["id"])["id"] == repository_id:
                try:
                    self.swarm.project(p["id"]).vc.remove_working_copy(repository, path)
                except Exception:
                    pass
        self.db.remove_working_copy(path)

    def reap(self) -> None:
        for item_id, t in list(self.running.items()):
            if not t.is_alive():
                t.join()
                del self.running[item_id]

    def candidates(self, until_idle: bool) -> list[tuple[tuple[Any, ...], ProjectContext, Any]]:
        now = time.time()
        out = []
        for p in self.db.projects():
            try:
                project = self.swarm.project(p["id"])
            except SwarmError as e:
                if self._skipped.get(p["name"]) != str(e):
                    self._skipped[p["name"]] = str(e)
                    _say(f"swarm: skipping project {p['name']!r}: {e}")
                continue
            self._skipped.pop(p["name"], None)
            states = project.config.states
            dist = distance_to_end(states)
            for item in self.db.items(p["id"]):
                if item["claim"] is not None or item["stalled"] or item["id"] in self.running:
                    continue
                if item["state"] not in states:
                    Lifecycle(self.db, project).stall(item["id"], f"its state {item['state']!r} is no longer in the configuration")
                    continue
                state = states[item["state"]]
                if state.is_terminal:
                    continue
                rest = item["rest_until"]
                if (until_idle and rest > 0) or rest > now:
                    continue
                impact = effective_impact(item) or UNRATED_IMPACT
                key = (-impact, dist.get(item["state"], 99), item["created_at"], item["id"])
                out.append((key, project, item))
        out.sort(key=lambda c: c[0])
        return out

    def dispatch(self, until_idle: bool) -> int:
        n = 0
        for _, project, item in self.candidates(until_idle):
            servers = first_servers(project, item["state"])
            lease = None
            if servers is not None:
                lease = self.swarm.pool.try_acquire(servers)
                if lease is None:
                    continue
            token = uuid.uuid4().hex
            if not self.db.claim(item["id"], token):
                if lease:
                    self.swarm.pool.release(lease)
                continue
            transition = Transition(self.swarm, project, item["id"], token, lease)
            t = threading.Thread(target=self._run, args=(transition,), name=f"item-{item['id']}", daemon=True)
            self.running[item["id"]] = t
            t.start()
            n += 1
        return n

    def _run(self, transition: Transition) -> None:
        try:
            transition.run()
        finally:
            self._wake.set()


def _say(line: str) -> None:
    print(line, flush=True)
