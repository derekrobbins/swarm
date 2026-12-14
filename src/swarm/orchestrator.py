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

from swarm.engine import Env, Transition
from swarm.errors import SwarmError
from swarm.machine import distance_to_done
from swarm.modules.contracts import VERSION_CONTROL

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
        envs = self.startup()
        if not envs and until_idle:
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

    def startup(self) -> dict[int, Env]:
        """Release leftover claims, refuse bad modules or configuration, and clear leftover working copies."""
        self.db.release_all_claims()
        self.db.x("UPDATE items SET rest_until=0")
        envs = {}
        for p in self.db.projects():
            try:
                env = self.swarm.checked_env(p["id"])
                env.sandbox()
                envs[p["id"]] = env
            except SwarmError as e:
                raise SwarmError(f"project {p['name']!r}: {e}") from e
        self.sweep(envs)
        return envs

    def sweep(self, envs: dict[int, Env] | None = None) -> None:
        """Remove every working copy with no live claim, including any left by a crash."""
        self._last_sweep = time.monotonic()
        root = self.swarm.paths.working_copies_dir
        for wc in self.db.working_copies():
            if wc["claim"] is None:
                self._remove(wc["location"], wc["repository_id"], wc["path"])
        for p in self.db.projects():
            env = (envs or {}).get(p["id"])
            try:
                env = env or self.swarm.env(p["id"])
                vc = env.modules.get(VERSION_CONTROL)
                known = {w["path"] for w in self.db.working_copies()}
                for path in vc.list_working_copies(env.repo_path):
                    resolved = Path(path).resolve()
                    if root.resolve() in resolved.parents and str(path) not in known and not any(
                        Path(k).resolve() == resolved for k in known
                    ):
                        vc.remove_working_copy(env.repo_path, path)
            except Exception:
                continue

    def _remove(self, repo: str, repository_id: int, path: str) -> None:
        for p in self.db.projects():
            if self.db.repository(p["id"])["id"] == repository_id:
                try:
                    self.swarm.env(p["id"]).modules.get(VERSION_CONTROL).remove_working_copy(repo, path)
                except Exception:
                    pass
        self.db.remove_working_copy(path)

    def reap(self) -> None:
        for item_id, t in list(self.running.items()):
            if not t.is_alive():
                t.join()
                del self.running[item_id]

    def candidates(self, until_idle: bool) -> list[tuple[tuple[Any, ...], Env, Any]]:
        now = time.time()
        out = []
        for p in self.db.projects():
            try:
                env = self.swarm.env(p["id"])
            except SwarmError as e:
                print(f"swarm: skipping project {p['name']!r}: {e}")
                continue
            states = env.config.states
            dist = distance_to_done(states, env.config.done_state)
            done = env.config.done_state
            for item in self.db.items(p["id"]):
                if item["claim"] is not None or item["stalled"] or item["id"] in self.running:
                    continue
                if item["state"] not in states:
                    self.db.stall(item["id"], f"its state {item['state']!r} is no longer in the configuration")
                    continue
                work = states[item["state"]].work()
                if not work or work[0].action == "operator":
                    continue
                rest = item["rest_until"]
                if (until_idle and rest > 0) or rest > now:
                    continue
                if any(b["state"] != done for b in self.db.blockers(item["id"])):
                    continue
                impact = item["impact_override"] or item["impact"] or UNRATED_IMPACT
                key = (-impact, dist.get(item["state"], 99), item["created_at"], item["id"])
                out.append((key, env, item))
        out.sort(key=lambda c: c[0])
        return out

    def first_servers(self, env: Env, state: str) -> list[str] | None:
        """The model servers the state's first worker can use, or None if it starts with no worker."""
        step = env.state(state).work()[0]
        skill_name = step.skill or (step.with_.get("consequential") if step.action == "resolve" else None)
        if not skill_name or skill_name not in env.skills:
            return None
        skill = env.skills[skill_name]
        settings = env.config.skills.get(skill.name)
        model = (settings.model if settings else None) or skill.model or env.config.default_model
        if model is None or model not in env.config.models:
            return None
        return env.config.models[model].servers

    def dispatch(self, until_idle: bool) -> int:
        n = 0
        for _, env, item in self.candidates(until_idle):
            servers = self.first_servers(env, item["state"])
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
            transition = Transition(self.swarm, env, item["id"], token, lease)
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
