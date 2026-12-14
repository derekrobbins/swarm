"""The orchestrator: one foreground process that serves every registered project.

It picks resting items highest impact first, then closest to done, then oldest; skips
claimed and stalled items and any with an undone blocker; and runs one transition per
item, with each model server taking one worker at a time.
"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from swarm.actions import REGISTRY
from swarm.engine import Transition
from swarm.items import effective_impact
from swarm.project import ProjectContext
from swarm.workers import choose_model
from swarm.errors import SwarmError
from swarm.machine import distance_to_done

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

    def run(self, until_idle: bool = False) -> None:
        contexts = self.startup()
        if not contexts and until_idle:
            return
        try:
            while True:
                self.reap()
                dispatched = self.dispatch(until_idle)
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

    def startup(self) -> dict[int, ProjectContext]:
        """Release leftover claims, refuse bad modules or configuration, and clear leftover working copies."""
        self.db.release_all_claims()
        self.db.x("UPDATE items SET rest_until=0")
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
                for path in vc.list_working_copies(project.repo_path):
                    resolved = Path(path).resolve()
                    if root.resolve() in resolved.parents and str(path) not in known and not any(
                        Path(k).resolve() == resolved for k in known
                    ):
                        vc.remove_working_copy(project.repo_path, path)
            except Exception:
                continue

    def _remove(self, repo: str, repository_id: int, path: str) -> None:
        for p in self.db.projects():
            if self.db.repository(p["id"])["id"] == repository_id:
                try:
                    self.swarm.project(p["id"]).vc.remove_working_copy(repo, path)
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
                print(f"swarm: skipping project {p['name']!r}: {e}")
                continue
            states = project.config.states
            dist = distance_to_done(states, project.config.done_state)
            done = project.config.done_state
            for item in self.db.items(p["id"]):
                if item["claim"] is not None or item["stalled"] or item["id"] in self.running:
                    continue
                if item["state"] not in states:
                    self.db.stall(item["id"], f"its state {item['state']!r} is no longer in the configuration")
                    continue
                state = states[item["state"]]
                if state.is_terminal or state.waits_for_operator:
                    continue
                rest = item["rest_until"]
                if (until_idle and rest > 0) or rest > now:
                    continue
                if any(b["state"] != done for b in self.db.blockers(item["id"])):
                    continue
                impact = effective_impact(item) or UNRATED_IMPACT
                key = (-impact, dist.get(item["state"], 99), item["created_at"], item["id"])
                out.append((key, project, item))
        out.sort(key=lambda c: c[0])
        return out

    def first_servers(self, project: ProjectContext, state: str) -> list[str] | None:
        """The model servers the state's first worker can use, or None if it starts with no worker."""
        step = project.state(state).work()[0]
        skill_name = step.skill or REGISTRY[step.action or ""].first_skill(step.with_)
        if not skill_name or skill_name not in project.skills:
            return None
        model = choose_model(project.config, project.skills[skill_name])
        return model.model.servers if model else None

    def dispatch(self, until_idle: bool) -> int:
        n = 0
        for _, project, item in self.candidates(until_idle):
            servers = self.first_servers(project, item["state"])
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
