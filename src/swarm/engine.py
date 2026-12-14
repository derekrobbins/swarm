"""Doing the work an item waits for, recording what it produced, and moving it on.

Nothing here knows the names of the default states, skills or facts. A state's work is
its configured steps: skills, which write the facts the step names (each recorded by its
type in the facts table), and Swarm's own actions (see actions.py).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from pydantic import BaseModel, ValidationError

from swarm.actions import REGISTRY, Outcome
from swarm.config import Step
from swarm.db import now
from swarm.environment import worker_environment
from swarm.errors import ConfigError, Stall
from swarm.findings import check_quote
from swarm.items import ItemContext, Piece, effective_impact
from swarm.machine import passes
from swarm.modules.contracts import AGENT, MODEL
from swarm.project import ProjectContext
from swarm.results import build_schema
from swarm.skills import Skill
from swarm.working_copies import WorkerFailure, WorkingCopies
from swarm.workers import (
    Assignment, bridged_tools, call_with_time_limit, choose_model, direct_tools, scratch_dir, validation_feedback,
)

if TYPE_CHECKING:
    from swarm.app import Swarm

AfterResult = Callable[[BaseModel, "Path | None", int], None]


class Transition:
    """One pick-up of one item: run its state's steps, record results, route it."""

    def __init__(self, swarm: Swarm, project: ProjectContext, item_id: int, token: str, lease: str | None = None):
        self.swarm = swarm
        self.db = swarm.db
        self.project = project
        self.item = ItemContext(swarm.db, project, item_id)
        self.working_copies = WorkingCopies(self.item, swarm.paths.working_copies_dir)
        self.token = token
        self.lease = lease
        self.state = self.item.row["state"]

    # Running

    def run(self) -> None:
        try:
            self._run()
        except Stall as e:
            self.db.stall(self.item.id, str(e))
        except Exception as e:  # a bug or a module raising outside a worker: never strand the item
            self.db.stall(self.item.id, f"{type(e).__name__}: {e}")
        finally:
            if self.lease is not None:
                self.swarm.pool.release(self.lease)
                self.lease = None
            self.db.release(self.item.id, self.token)
            self.swarm.mirror(self.project, self.item.id)

    def _run(self) -> None:
        for step in self.project.state(self.state).work():
            if step.requires and not passes(step.requires, self.item.view(), self.project.checks):
                continue
            if step.skill:
                self.run_skill_step(step)
                continue
            assert step.action is not None
            if REGISTRY[step.action].run(self, step.with_) is Outcome.REST:
                self.rest()
                return
        self.db.set_fact(self.item.id, f"completed:{self.state}", True)
        self.item.route(self.state, f"after {self.state}")

    def rest(self) -> None:
        self.db.set_item(self.item.id, rest_until=time.time() + max(self.project.config.limits.poll_interval, 0.001))

    # Workers

    def run_skill_step(self, step: Step) -> None:
        assert step.skill is not None
        skill = self.project.skill(step.skill)

        def after(result: BaseModel, wc: Path | None, run_id: int) -> None:
            if skill.working_copy == "branch":
                assert wc is not None
                self.working_copies.commit(wc, skill.name)
            self.record_result(step.writes, result, run_id, wc)

        self.run_worker(skill, step.reads, step.writes, after)

    def schema(self, writes: list[str]) -> type[BaseModel]:
        config = self.project.config
        return build_schema("-".join(writes), {name: config.facts[name] for name in writes}, config.kinds)

    def run_worker(self, skill: Skill, reads: list[str], writes: list[str], after: AfterResult | None = None) -> BaseModel:
        """Run one worker with Swarm's retries, validation and time limit. Returns the validated result."""
        config = self.project.config
        model = choose_model(config, skill)
        if model is None:
            raise Stall(f"no model is configured for skill {skill.name!r}")
        job = Assignment(skill, model, self.item.render_inputs(reads), self.schema(writes))
        limits = config.limits
        write_facts = self.project.state(self.state).write_files
        last_error = ""
        for attempt in range(1, limits.worker_retries + 2):
            wc = self.working_copies.prepare(skill.working_copy, write_facts)
            failed = False
            try:
                feedback: str | None = None
                for _ in range(limits.validation_retries + 1):
                    server = self.acquire_server(model.model.servers)
                    run_id = self.db.start_run(self.item.id, self.state, skill.name, skill.runs_on, attempt, job.inputs, model.name, server)
                    try:
                        outcome = self.call(job, run_id, server, feedback, wc)
                    finally:
                        ended = now()
                        self.swarm.pool.release(server)
                    log = outcome.get("log")
                    if not outcome.get("ok"):
                        last_error = str(outcome.get("error") or "the worker failed")
                        self.db.end_run(run_id, outcome.get("outcome", "failed"), error=last_error, log=log, ended_at=ended)
                        failed = True
                        break
                    raw = outcome.get("result")
                    try:
                        parsed = job.schema.model_validate(raw)
                    except ValidationError as e:
                        last_error = feedback = validation_feedback(e)
                        self.db.end_run(run_id, "invalid", result=raw, error=last_error, log=log, ended_at=ended)
                        continue
                    problem = self.check_references(writes, parsed)
                    if problem:
                        last_error = feedback = problem
                        self.db.end_run(run_id, "invalid", result=raw, error=last_error, log=log, ended_at=ended)
                        continue
                    if after is not None:
                        try:
                            after(parsed, wc, run_id)
                        except WorkerFailure as e:
                            last_error = str(e)
                            self.db.end_run(run_id, "failed", result=raw, error=last_error, log=log, ended_at=ended)
                            failed = True
                            break
                    self.db.end_run(run_id, "ok", result=parsed.model_dump(mode="json"), log=log, ended_at=ended)
                    return parsed
                else:
                    raise Stall(f"{skill.name} returned an invalid result {limits.validation_retries + 1} times. {last_error}")
            finally:
                self.working_copies.discard(skill.working_copy, wc, failed)
        raise Stall(f"{skill.name} failed {limits.worker_retries + 1} times; last error: {last_error}")

    def acquire_server(self, servers: list[str]) -> str:
        """The server reserved when the item was picked up serves the first worker that can use it."""
        if self.lease is not None:
            held, self.lease = self.lease, None
            if held in servers:
                return held
            self.swarm.pool.release(held)
        return self.swarm.pool.acquire(servers)

    def call(self, job: Assignment, run_id: int, server: str, feedback: str | None, wc: Path | None) -> dict[str, Any]:
        config, skill = self.project.config, job.skill
        server_cfg = config.model_servers[server]
        request: dict[str, Any] = {
            "run_id": str(run_id),
            "context": {"skill": skill.name, "item_id": self.item.id, "project": self.project.row["name"], "state": self.state},
            "instructions": skill.instructions,
            "inputs": job.inputs,
            "feedback": feedback,
            "schema": job.schema.model_json_schema(),
            "time_limit": job.model.time_limit,
            "server": {"url": server_cfg.url, "api_key": os.environ.get(server_cfg.api_key["env"]) if server_cfg.api_key else None},
            "model": {"id": job.model.model.id, "context_window": job.model.model.context_window, "thinking": job.model.thinking},
        }
        grace = config.limits.time_limit_grace
        if skill.runs_on == "model":
            return call_with_time_limit(self.project.modules.get(MODEL).call, request, job.model.time_limit, grace, None)
        assert wc is not None
        agent = self.project.modules.get(AGENT)
        scratch = scratch_dir(self.swarm.paths.runs_dir, run_id)
        bridged, handler = bridged_tools(self.project, self.db, self.item.id, skill, run_id)
        token = self.swarm.bridge.grant({t["name"] for t in bridged}, handler) if bridged else None
        request.update(
            tools=direct_tools(self.project, skill),
            bridged_tools=bridged,
            tool_bridge={"url": self.swarm.bridge.url, "token": token} if token else None,
            working_copy=str(wc),
            scratch=str(scratch),
            command_prefix=self.project.sandbox_prefix(wc, [str(scratch)]),
            environment=worker_environment(config.worker_environment),
        )
        try:
            return call_with_time_limit(agent.run, request, job.model.time_limit, grace, getattr(agent, "cancel", None))
        finally:
            if token:
                self.swarm.bridge.revoke(token)

    def check_references(self, writes: list[str], result: BaseModel) -> str | None:
        """Facts of type items must name items of this project outside this item's own tree."""
        config, own = self.project.config, set(ItemContext(self.db, self.project, self.item.top_id()).tree())
        problems = []
        for name in writes:
            if config.facts[name].type != "items":
                continue
            for item_id in getattr(result, name):
                row = self.db.item(item_id)
                if row is None or row["project_id"] != self.project.row["id"]:
                    problems.append(f"- {name}: there is no item {item_id} in this project")
                elif item_id in own:
                    problems.append(f"- {name}: item {item_id} is part of this item's own work")
        return "Your result named items it may not:\n" + "\n".join(problems) if problems else None

    # Recording results by fact type

    def record_result(self, writes: list[str], result: BaseModel, run_id: int, wc: Path | None) -> None:
        db, item_id, config = self.db, self.item.id, self.project.config
        dumped = result.model_dump(mode="json")
        for name in writes:
            fact = config.facts[name]
            value = getattr(result, name)
            match fact.type:
                case "kind" | "impact" | "title":
                    if fact.type == "impact" and self.item.row["impact_override"] is not None:
                        db.set_fact(item_id, name, value, run_id)
                    else:
                        db.set_item(item_id, **{fact.type: value})
                case "questions":
                    self.raise_questions(name, value)
                case "children":
                    self.add_children(name, [Piece(c.title, c.description, c.blockers) for c in value])
                case "findings":
                    kept = []
                    for f in value:
                        ok, reason = check_quote(f.source, f.quote, wc, lambda url: db.fetched(item_id, url))
                        db.add_finding(item_id, run_id, name, f.claim, f.source, f.quote, ok, reason)
                        if ok:
                            kept.append({"claim": f.claim, "source": f.source, "quote": f.quote})
                    db.set_fact(item_id, name, kept, run_id)
                case "option":
                    assert fact.choices is not None
                    choices = db.facts(item_id).get(fact.choices) or []
                    db.set_fact(item_id, name, choices[value] if value is not None and 0 <= value < len(choices) else None, run_id)
                case _:
                    db.set_fact(item_id, name, dumped[name], run_id)

    def _add_child(self, via: str, request: str, title: str | None, state: str, kind: str | None) -> int:
        row = self.item.row
        return self.db.add_item(
            row["project_id"], request, state, title=title, kind=kind or row["kind"], impact=effective_impact(row),
            parent_id=self.item.id, depth=row["depth"] + 1, via=via,
        )

    def raise_questions(self, via: str, questions: list[Any]) -> None:
        """Each question becomes a child item, its parts recorded as the facts `parts` names."""
        creates = self.project.config.facts[via].creates
        assert creates is not None
        for q in questions:
            question_id = self._add_child(via, q.question, None, creates.state, creates.kind)
            parts = {"options": q.options, "recommended": q.options[q.recommended], "tradeoffs": q.tradeoffs}
            for part, fact in creates.parts.items():
                self.db.set_fact(question_id, fact, parts[part])
            self.swarm.mirror(self.project, question_id)

    def add_children(self, via: str, children: list[Piece], kind: str | None = None) -> None:
        """Decomposition: each piece becomes a child entering the state the `via` fact's
        `creates` names, with blockers on earlier pieces, after any drafted files."""
        creates = self.project.config.facts[via].creates
        assert creates is not None
        db, row = self.db, self.item.row
        limit = self.project.config.limits.depth_limit
        if row["depth"] + 1 > limit:
            raise Stall(f"decomposition depth limit reached ({limit})")
        first: int | None = None
        files_first = creates.files_first
        facts = db.facts(self.item.id)
        if files_first and facts.get(files_first.fact):
            # The drafted files go in first, in their own child that every other child waits for.
            first = self._add_child(via, files_first.title, files_first.title, files_first.state, creates.kind)
            db.set_fact(first, files_first.fact, facts[files_first.fact])
            for k, v in files_first.facts.items():
                db.set_fact(first, k, v)
            db.set_fact(self.item.id, files_first.fact, None)
        created: list[int] = []
        for child in children:
            child_id = self._add_child(via, child.description, child.title, creates.state, kind or creates.kind)
            for b in child.blockers:
                db.add_blocker(child_id, created[b], via)
            if first is not None:
                db.add_blocker(child_id, first, via)
            created.append(child_id)
        for child_id in ([first] if first else []) + created:
            self.swarm.mirror(self.project, child_id)


def validate_project(project: ProjectContext) -> None:
    """Check that a project's skills and modules fit its configuration, before running."""
    from swarm.machine import validate_requirements
    from swarm.skills import validate_tools

    validate_tools(project.skills, set(project.modules.tools()))
    for name, s in project.config.states.items():
        validate_requirements(s.requires, where=f"state {name!r}", module_checks=project.checks)
        for step in s.work():
            validate_requirements(step.requires, where=f"state {name!r}", module_checks=project.checks)
            if step.skill and step.skill not in project.skills:
                raise ConfigError(f"state {name!r} uses skill {step.skill!r}, which does not exist")
