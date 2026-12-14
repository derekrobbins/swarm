"""Running the worker for one skill step.

A state's step names a skill and the facts its worker reads and writes. Everything between
that and the facts being recorded happens here: choosing the model, the first of the step's
models with a free slot, taking a model server, preparing a working copy, calling the
Harness module under a time limit Swarm enforces itself, validating the result and sending
back what was wrong (ADR 0004), trying a failed worker again, lending the worker its bridged
tools for the length of the run, and keeping the history of every run.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from swarm.bridge import FETCH_PAGE_TOOL, SEARCH_WEB_TOOL, ToolBridge
from swarm.config import Config, ModelDecl, Step
from swarm.db import now
from swarm.environment import worker_environment
from swarm.errors import Stall
from swarm.facts import Recording, build_schema, check_result, record_result
from swarm.items import ItemContext, Lifecycle
from swarm.modules.contracts import (
    HARNESS, SEARCH_WEB, WEB_SEARCH, BridgedTool, WebSearch, HarnessRequest, Outcome, SuppliesTools,
)
from swarm.paths import Paths
from swarm.project import ProjectContext
from swarm.servers import ServerPool
from swarm.skills import Skill
from swarm.working_copies import WorkerFailure, WorkingCopies

ToolHandler = Callable[[str, dict[str, Any]], Any]
Request = TypeVar("Request", bound=HarnessRequest)


class Shared(Protocol):
    """What every worker run in one Swarm process shares."""

    @property
    def pool(self) -> ServerPool: ...

    @property
    def bridge(self) -> ToolBridge: ...

    @property
    def paths(self) -> Paths: ...


@dataclass(frozen=True)
class _ModelChoice:
    name: str
    model: ModelDecl
    thinking: str | None


@dataclass(frozen=True)
class _Job:
    """One worker's job, the same for every attempt at it."""

    skill: Skill
    models: list[_ModelChoice]  # in order of preference
    time_limit: float
    inputs: str
    schema: type[BaseModel]
    writes: list[str]
    options: dict[str, Any]  # the step's, given to the harness as they are


@dataclass(frozen=True)
class _Ended:
    """How one call to a module ended, as the run's history records it."""

    ok: bool
    result: Any = None
    error: str = ""
    log: str | None = None
    timed_out: bool = False


class _Failed(Exception):
    """The worker failed; its attempt is discarded and another may be made."""


def first_servers(project: ProjectContext, state: str) -> list[str] | None:
    """The model servers the state's first worker can use, those of its first model first,
    or None if it starts with no worker."""
    step = project.state(state).work()[0]
    if not step.skill or step.skill not in project.skills:
        return None
    models = choose_models(project.config, step, project.skills[step.skill])
    return _servers(models) or None


class Workers:
    """The workers of one transition of one item. `lease` is a model server reserved when
    the item was picked up, which serves the first worker whose models it serves."""

    def __init__(self, shared: Shared, item: ItemContext, items: Lifecycle, state: str, lease: str | None = None):
        self.shared = shared
        self.item = item
        self.items = items
        self.db = item.db
        self.project = item.project
        self.working_copies = WorkingCopies(item, shared.paths.working_copies_dir)
        self.state = state
        self.lease = lease

    def run(self, step: Step) -> None:
        """Run the step's skill until a worker's result is valid and its facts are recorded.
        Raises Stall when the workers keep failing or keep returning invalid results."""
        assert step.skill is not None
        config, skill = self.project.config, self.project.skill(step.skill)
        models = choose_models(config, step, skill)
        if not models:
            raise Stall(f"no model is declared to run skill {skill.name!r}")
        settings = config.skills.get(skill.name)
        time_limit = (settings.time_limit if settings else None) or skill.time_limit
        schema = build_schema("-".join(step.writes), {name: config.facts[name] for name in step.writes}, config.kinds, config.facts)
        job = _Job(skill, models, time_limit, self.item.render_inputs(step.reads), schema, step.writes, step.options)
        attempts = config.limits.worker_retries + 1
        error = ""
        for attempt in range(1, attempts + 1):
            wc = self.working_copies.prepare(skill.working_copy, self.project.state(self.state).write_files)
            failed = False
            try:
                self._attempt(job, attempt, wc)
                return
            except _Failed as e:
                failed, error = True, str(e)
            finally:
                self.working_copies.discard(skill.working_copy, wc, failed)
        raise Stall(f"{skill.name} failed {attempts} times; last error: {error}")

    def release(self) -> None:
        """Give back the reserved server if no worker used it."""
        if self.lease is not None:
            self.shared.pool.release(self.lease)
            self.lease = None

    # One attempt

    def _attempt(self, job: _Job, attempt: int, wc: Path | None) -> None:
        """One worker in one working copy, asked again with what was wrong while its result is invalid."""
        db, skill, pool = self.db, job.skill, self.shared.pool
        asks = self.project.config.limits.validation_retries + 1
        feedback: str | None = None
        for _ in range(asks):
            server, model = self._server(job.models)
            run_id = db.start_run(self.item.id, self.state, skill.name, self._harness_name(), attempt, job.inputs, model.name, server)
            try:
                call = self._call(job, model, run_id, server, feedback, wc)
            finally:
                ended = now()
                pool.release(server)
            log = call.log
            if not call.ok:
                db.end_run(run_id, "timeout" if call.timed_out else "failed", error=call.error, log=log, ended_at=ended)
                raise _Failed(call.error)
            raw = call.result
            try:
                result = job.schema.model_validate(raw)
            except ValidationError as e:
                result, feedback = None, _validation_feedback(e)
            else:
                feedback = check_result(Recording(self.item, self.items), job.writes, result)
            if result is None or feedback:
                db.end_run(run_id, "invalid", result=raw, error=feedback, log=log, ended_at=ended)
                continue
            try:
                if skill.working_copy == "branch":
                    assert wc is not None
                    self.working_copies.commit(wc, skill.name)
                record_result(Recording(self.item, self.items, run_id, wc), job.writes, result)
            except WorkerFailure as e:
                db.end_run(run_id, "failed", result=raw, error=str(e), log=log, ended_at=ended)
                raise _Failed(str(e)) from e
            db.end_run(run_id, "ok", result=result.model_dump(mode="json"), log=log, ended_at=ended)
            return
        raise Stall(f"{skill.name} returned an invalid result {asks} times. {feedback}")

    def _server(self, models: list[_ModelChoice]) -> tuple[str, _ModelChoice]:
        """A model server for one run, and the model to run on it: the reserved server if
        one of the models runs on it, else the first model with a free slot, else the first
        server freed among them all. The run uses the first listed model its server serves."""
        pool, servers = self.shared.pool, _servers(models)
        if self.lease is not None:
            held, self.lease = self.lease, None
            if held in servers:
                return held, _served_by(models, held)
            pool.release(held)
        for model in models:
            server = pool.try_acquire(model.model.servers)
            if server is not None:
                return server, model
        server = pool.acquire(servers)
        return server, _served_by(models, server)

    # Calling the module

    def _call(self, job: _Job, model: _ModelChoice, run_id: int, server: str, feedback: str | None,
              wc: Path | None) -> _Ended:
        config, skill, project = self.project.config, job.skill, self.project
        server_cfg = config.model_servers[server]
        grace = config.limits.time_limit_grace
        harness = project.modules.get(HARNESS)
        scratch = self.shared.paths.run_dir(run_id)
        scratch.mkdir(parents=True, exist_ok=True)
        directory = wc or scratch  # a skill with no working copy starts in its scratch directory
        bridged, handler = self._bridged_tools(skill, run_id)
        bridge = self.shared.bridge if bridged else None
        token = bridge.grant({t["name"] for t in bridged}, handler) if bridge else None
        module_tools = project.modules.tools()
        request: HarnessRequest = {
            "run_id": str(run_id),
            "context": {"skill": skill.name, "item_number": self.item.number, "project": project.row["name"], "state": self.state},
            "instructions": skill.instructions,
            "inputs": job.inputs,
            "feedback": feedback,
            "schema": job.schema.model_json_schema(),
            "time_limit": job.time_limit,
            "server": {"url": server_cfg.url, "api_key": os.environ.get(server_cfg.api_key["env"]) if server_cfg.api_key else None},
            "model": {"id": model.model.id, "context_window": model.model.context_window, "thinking": model.thinking},
            "tools": [t for t in skill.tools if t != SEARCH_WEB and t not in module_tools],  # those the Harness module provides itself
            "bridged_tools": bridged,
            "tool_bridge": {"url": bridge.url, "token": token} if bridge and token else None,
            "working_copy": str(directory),
            "scratch": str(scratch),
            "command_prefix": project.sandbox_prefix(directory, [str(scratch)], readable=self._module_files(HARNESS)),
            "environment": worker_environment(config.worker_environment),
            "options": dict(job.options),
        }
        try:
            return _call_with_time_limit(harness.run, request, job.time_limit, grace, harness.cancel)
        finally:
            if bridge and token:
                bridge.revoke(token)

    def _harness_name(self) -> str:
        choice = self.project.config.module_choice(HARNESS)
        assert choice is not None, "the project check confirms a harness is configured before any worker runs"
        return choice.module

    def _module_files(self, module_type: str) -> list[str]:
        """The module's own directory. Its worker must be able to read it, since a module may
        point the worker at files it ships, and it may be installed where a Sandbox hides."""
        directory = self.project.modules.directory(module_type)
        return [str(directory)] if directory else []

    def _bridged_tools(self, skill: Skill, run_id: int) -> tuple[list[BridgedTool], ToolHandler]:
        """The tools a worker reaches through the bridge, and the handler that serves them.
        Fetched pages are kept, so findings quoting them can be checked."""
        project, db, item_id = self.project, self.db, self.item.id
        module_tools = project.modules.tools()
        tools: list[BridgedTool] = []
        if SEARCH_WEB in skill.tools:
            tools += [SEARCH_WEB_TOOL, FETCH_PAGE_TOOL]
        for name in skill.tools:
            if name in module_tools:
                spec, _ = module_tools[name]
                tools.append({"name": spec.name, "description": spec.description, "parameters": spec.parameters})

        def _web() -> WebSearch:
            web = project.modules.get(WEB_SEARCH)
            assert web is not None, "the project check confirms web search is configured for a skill that uses it"
            return web

        def handler(name: str, args: dict[str, Any]) -> Any:
            if name == SEARCH_WEB_TOOL["name"]:
                return _web().search(str(args["query"]), int(args.get("limit") or 8))
            if name == FETCH_PAGE_TOOL["name"]:
                page = _web().fetch(str(args["url"]))
                db.add_fetched(item_id, run_id, str(args["url"]), page["content"])
                return page
            _, module_type = module_tools[name]
            supplier: SuppliesTools = project.modules.get(module_type)
            return supplier.call_tool(name, args)

        return tools, handler


def choose_models(config: Config, step: Step, skill: Skill) -> list[_ModelChoice]:
    """The models the step's worker may run on, in order of preference: the step's own list,
    else the configuration's setting for the skill, else the default model, else every
    declared model in the order declared, so the worker takes whichever has a free server.
    Thinking comes from the step, then the skill's setting, then the model."""
    settings = config.skills.get(skill.name)
    if step.models:
        names = step.models
    elif settings and settings.model:
        names = [settings.model]
    elif config.default_model:
        names = [config.default_model]
    else:
        names = list(config.models)
    thinking = step.thinking or (settings.thinking if settings else None)
    return [_ModelChoice(name=n, model=config.models[n], thinking=thinking or config.models[n].thinking)
            for n in names if n in config.models]


def _servers(models: list[_ModelChoice]) -> list[str]:
    """Every server the models run on, each once, in the models' order."""
    return list(dict.fromkeys(s for m in models for s in m.model.servers))


def _served_by(models: list[_ModelChoice], server: str) -> _ModelChoice:
    return next(m for m in models if server in m.model.servers)


def _validation_feedback(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(result)"
        lines.append(f"- {loc}: {err['msg']}")
    return "Your result did not match the required schema:\n" + "\n".join(lines)


def _call_with_time_limit(fn: Callable[[Request], Outcome], request: Request, time_limit: float,
                          grace: float, cancel: Callable[[str], None] | None) -> _Ended:
    """Call a module, ending the run if it outlives its time limit plus grace. Whatever the
    module does, the answer is a result or a failure, never an exception."""
    ended: list[_Ended] = []
    run_id = request["run_id"]

    def target() -> None:
        try:
            out: Any = fn(request)
        except Exception as e:
            ended.append(_Ended(False, error=f"{type(e).__name__}: {e}"))
            return
        if not isinstance(out, dict):  # a module is not trusted to keep its contract
            ended.append(_Ended(False, error="the module returned no result"))
        elif out.get("ok"):
            ended.append(_Ended(True, result=out.get("result"), log=out.get("log")))
        else:
            ended.append(_Ended(False, error=str(out.get("error") or "the worker failed"), log=out.get("log")))

    thread = threading.Thread(target=target, daemon=True, name=f"worker-{run_id}")
    thread.start()
    thread.join(time_limit + grace)
    if thread.is_alive():
        if cancel is not None:
            try:
                cancel(run_id)
            except Exception:
                pass
        return _Ended(False, error=f"timed out after {time_limit:g}s", timed_out=True)
    return ended[0]
