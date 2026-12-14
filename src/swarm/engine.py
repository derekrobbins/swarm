"""Doing the work an item waits for, recording what it produced, and moving it on.

Nothing here knows the names of the default states. A state's work is its configured
steps: skills, whose results are recorded according to their field types, and Swarm's own
actions (resolve, operator, wait, merge).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import BaseModel, ValidationError

from swarm.bridge import FETCH_PAGE_TOOL, SEARCH_WEB_TOOL
from swarm.config import Config, StateDef
from swarm.db import now
from swarm.environment import worker_environment
from swarm.errors import ConfigError, Stall
from swarm.findings import check_quote
from swarm.machine import ItemView, ModuleCheck, passes, route
from swarm.modules.contracts import (
    AGENT, CODE_HOSTING, MODEL, SANDBOX, SEARCH_WEB, VERSION_CONTROL, WEB_SEARCH,
)
from swarm.modules.registry import ProjectModules
from swarm.skills import Skill

if TYPE_CHECKING:
    from swarm.app import Swarm

PROTECTED_DIR = ".swarm"
MAX_DIFF = 20_000
MAX_OUTPUT = 10_000


class WorkerFailure(Exception):
    """The worker's attempt is discarded and counted as failed."""


class _Rest:
    pass


REST = _Rest()


@dataclass
class Env:
    """Everything one project's work needs, read fresh so configuration changes apply at once."""

    project: Any
    repo: Any
    folder: Path
    config: Config
    modules: ProjectModules
    skills: dict[str, Skill]
    checks: dict[str, ModuleCheck]

    @property
    def repo_path(self) -> str:
        return self.repo["location"]

    @property
    def main_branch(self) -> str:
        return self.repo["main_branch"]

    def state(self, name: str) -> StateDef:
        return self.config.states[name]

    def sandbox(self) -> Any:
        """The configured Sandbox module, or None if none is configured. Raises if it is configured
        but cannot run here: agent workers never fall back to running unconfined."""
        sandbox = self.modules.get(SANDBOX)
        if sandbox is not None and not sandbox.available():
            choice = self.config.modules.get(SANDBOX)
            name = choice.module if choice else SANDBOX
            raise ConfigError(f"the Sandbox module {name!r} is not available here; install what it needs, "
                              "or set `modules: {sandbox: null}` to run agent workers unconfined")
        return sandbox

    def skill(self, name: str) -> Skill:
        if name not in self.skills:
            raise Stall(f"no skill named {name!r}")
        return self.skills[name]


def integration_branch(top_id: int) -> str:
    return f"swarm/{top_id}"


def leaf_branch(top_id: int, item_id: int) -> str:
    return f"swarm/{top_id}-{item_id}"


def build_view(swarm: Swarm, env: Env, item_id: int) -> ItemView:
    db = swarm.db
    item = db.item(item_id)
    assert item is not None
    open_qs = db.questions(item_id, "open")
    done = env.config.done_state
    return ItemView(
        id=item_id,
        kind=item["kind"],
        state=item["state"],
        impact=item["impact_override"] or item["impact"],
        parent_id=item["parent_id"],
        origin=item["origin"],
        depth=item["depth"],
        facts=db.facts(item_id),
        open_questions=len(open_qs),
        consequential_questions=sum(1 for q in open_qs if q["consequential"]),
        settled_questions=len(db.questions(item_id, "settled")),
        children_done=[c["state"] == done for c in db.children(item_id)],
        blockers_done=[b["state"] == done for b in db.blockers(item_id)],
    )


def route_item(swarm: Swarm, env: Env, item_id: int, from_state: str, reason: str) -> str | None:
    """Move the item to the first next state whose requirements pass, or stall it."""
    db = swarm.db
    view = build_view(swarm, env, item_id)
    states = env.config.states
    r = route(states, view, from_state, env.checks)
    if r.target is None:
        db.stall(item_id, f"no state it may enter after {from_state!r}; requirements failed for {', '.join(r.tried) or 'every target'}")
        return None
    limit = env.config.visit_limit(r.target)
    if db.visits(item_id, r.target) >= limit:
        db.stall(item_id, f"visit limit reached: entered {r.target!r} {limit} times")
        return None
    origin = from_state if states[r.target].records_origin else None
    if not db.move(item_id, from_state, r.target, reason, origin=origin):
        return None
    db.set_item(item_id, rest_until=0)
    item = db.item(item_id)
    assert item is not None
    if item["parent_id"] is not None:
        db.set_item(item["parent_id"], rest_until=0)
    for dependent in db.q("SELECT item_id FROM blockers WHERE blocker_id=?", (item_id,)):
        db.set_item(dependent["item_id"], rest_until=0)
    return r.target


def render_inputs(swarm: Swarm, env: Env, item_id: int, names: list[str], extras: dict[str, Any]) -> str:
    """Only the facts a skill declares, so a small context window is not spent on history."""
    parts: list[str] = []
    for name in names:
        value = _input_value(swarm, env, item_id, name, extras)
        if value is None or value == [] or value == "":
            continue
        text = value if isinstance(value, str) else yaml.safe_dump(value, sort_keys=False, allow_unicode=True).strip()
        parts.append(f"## {name}\n\n{text}")
    return "\n\n".join(parts) if parts else "(no inputs)"


def _ancestors(swarm: Swarm, item_id: int) -> list[int]:
    chain: list[int] = []
    item = swarm.db.item(item_id)
    while item is not None and item["parent_id"] is not None:
        chain.append(item["parent_id"])
        item = swarm.db.item(item["parent_id"])
    return list(reversed(chain))


def _input_value(swarm: Swarm, env: Env, item_id: int, name: str, extras: dict[str, Any]) -> Any:
    if name in extras:
        return extras[name]
    if name.startswith("parent."):
        item = swarm.db.item(item_id)
        if item is None or item["parent_id"] is None:
            return None
        return _input_value(swarm, env, item["parent_id"], name[len("parent."):], {})
    if name.startswith("ancestors."):
        sub = name[len("ancestors."):]
        out = []
        for aid in _ancestors(swarm, item_id):
            v = _input_value(swarm, env, aid, sub, {})
            if v not in (None, "", []):
                a = swarm.db.item(aid)
                assert a is not None
                out.append({"item": a["title"] or a["request"], sub: v})
        return out
    db = swarm.db
    item = db.item(item_id)
    assert item is not None
    match name:
        case "request" | "title" | "kind":
            return item[name]
        case "impact":
            return item["impact_override"] or item["impact"]
        case "questions":
            return [{"question": q["text"], "answer": q["answer"]} for q in db.questions(item_id, "settled")]
        case "open_questions":
            return [q["text"] for q in db.questions(item_id, "open")]
        case "findings":
            return [{"claim": f["claim"], "source": f["source"], "quote": f["quote"]} for f in db.findings(item_id)]
        case "children":
            return [{"title": c["title"] or c["request"], "state": c["state"]} for c in db.children(item_id)]
    return db.facts(item_id).get(name)


def _validation_feedback(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(result)"
        lines.append(f"- {loc}: {err['msg']}")
    return "Your result did not match the required schema:\n" + "\n".join(lines)


class Transition:
    """One pick-up of one item: run its state's steps, record results, route it."""

    def __init__(self, swarm: Swarm, env: Env, item_id: int, token: str, lease: str | None = None):
        self.swarm = swarm
        self.db = swarm.db
        self.env = env
        self.item_id = item_id
        self.token = token
        self.lease = lease
        item = self.db.item(item_id)
        assert item is not None
        self.state = item["state"]

    # Running

    def run(self) -> None:
        try:
            self._run()
        except Stall as e:
            self.db.stall(self.item_id, str(e))
        except Exception as e:  # a bug or a module raising outside a worker: never strand the item
            self.db.stall(self.item_id, f"{type(e).__name__}: {e}")
        finally:
            if self.lease is not None:
                self.swarm.pool.release(self.lease)
                self.lease = None
            self.db.release(self.item_id, self.token)
            self.swarm.mirror(self.env, self.item_id)

    def _run(self) -> None:
        sdef = self.env.state(self.state)
        for step in sdef.work():
            if step.when and not passes(step.when, self.view(), self.env.checks):
                continue
            if step.skill:
                self.run_skill_step(step.skill)
            else:
                assert step.action is not None
                outcome = getattr(self, f"action_{step.action}")(step.with_)
                if outcome is REST:
                    self.rest()
                    return
        self.db.set_fact(self.item_id, f"completed:{self.state}", True)
        route_item(self.swarm, self.env, self.item_id, self.state, f"after {self.state}")

    def rest(self) -> None:
        self.db.set_item(self.item_id, rest_until=time.time() + max(self.env.config.limits.poll_interval, 0.001))

    def view(self) -> ItemView:
        return build_view(self.swarm, self.env, self.item_id)

    @property
    def item(self) -> Any:
        item = self.db.item(self.item_id)
        assert item is not None
        return item

    def top_id(self) -> int:
        chain = _ancestors(self.swarm, self.item_id)
        return chain[0] if chain else self.item_id

    # Skills

    def run_skill_step(self, skill_name: str) -> None:
        skill = self.env.skill(skill_name)

        def after(result: BaseModel, wc: Path | None, run_id: int) -> None:
            if skill.working_copy == "branch":
                assert wc is not None
                self.commit_and_verify(skill, wc, run_id)
            self.record_result(skill, result, run_id, wc)

        self.run_worker(skill, {}, after)

    def run_worker(self, skill: Skill, extras: dict[str, Any], after: Any = None) -> BaseModel:
        """Run one worker with Swarm's retries, validation and time limit. Returns the validated result."""
        config = self.env.config
        settings = config.skills.get(skill.name)
        model_name = (settings.model if settings else None) or skill.model or config.default_model
        if model_name is None or model_name not in config.models:
            raise Stall(f"no model is configured for skill {skill.name!r}")
        decl = config.models[model_name]
        thinking = (settings.thinking if settings else None) or skill.thinking or decl.thinking
        time_limit = (settings.time_limit if settings else None) or skill.time_limit
        schema = skill.schema(config.kinds)
        inputs = render_inputs(self.swarm, self.env, self.item_id, skill.inputs, extras)
        limits = config.limits
        last_error = ""
        for attempt in range(1, limits.worker_retries + 2):
            wc = self.prepare_working_copy(skill)
            failed = False
            try:
                feedback: str | None = None
                for _ in range(limits.validation_retries + 1):
                    server = self.acquire_server(decl.servers)
                    run_id = self.db.start_run(self.item_id, self.state, skill.name, skill.runner, attempt, inputs, model_name, server)
                    try:
                        outcome = self.call(skill, run_id, server, decl, thinking, time_limit, inputs, feedback, schema, wc)
                    finally:
                        ended = now()
                        self.swarm.pool.release(server)
                    if not outcome.get("ok"):
                        last_error = str(outcome.get("error") or "the worker failed")
                        self.db.end_run(run_id, outcome.get("outcome", "failed"), error=last_error, log=outcome.get("log"), ended_at=ended)
                        failed = True
                        break
                    raw = outcome.get("result")
                    try:
                        parsed = schema.model_validate(raw)
                    except ValidationError as e:
                        last_error = _validation_feedback(e)
                        feedback = last_error
                        self.db.end_run(run_id, "invalid", result=raw, error=last_error, log=outcome.get("log"), ended_at=ended)
                        continue
                    if after is not None:
                        try:
                            after(parsed, wc, run_id)
                        except WorkerFailure as e:
                            last_error = str(e)
                            self.db.end_run(run_id, "failed", result=raw, error=last_error, log=outcome.get("log"), ended_at=ended)
                            failed = True
                            break
                    self.db.end_run(run_id, "ok", result=parsed.model_dump(mode="json"), log=outcome.get("log"), ended_at=ended)
                    return parsed
                else:
                    raise Stall(f"{skill.name} returned an invalid result {limits.validation_retries + 1} times. {last_error}")
            finally:
                self.discard_working_copy(skill, wc, failed)
        raise Stall(f"{skill.name} failed {limits.worker_retries + 1} times; last error: {last_error}")

    def acquire_server(self, servers: list[str]) -> str:
        if self.lease is not None:
            held, self.lease = self.lease, None
            if held in servers:
                return held
            self.swarm.pool.release(held)
        return self.swarm.pool.acquire(servers)

    def call(self, skill: Skill, run_id: int, server: str, decl: Any, thinking: str | None, time_limit: float,
             inputs: str, feedback: str | None, schema: type[BaseModel], wc: Path | None) -> dict[str, Any]:
        config = self.env.config
        server_cfg = config.model_servers[server]
        api_key = os.environ.get(server_cfg.api_key["env"]) if server_cfg.api_key else None
        request: dict[str, Any] = {
            "run_id": str(run_id),
            "context": {"skill": skill.name, "item_id": self.item_id, "project": self.env.project["name"], "state": self.state},
            "instructions": skill.instructions,
            "inputs": inputs,
            "feedback": feedback,
            "schema": schema.model_json_schema(),
            "time_limit": time_limit,
            "server": {"url": server_cfg.url, "api_key": api_key},
            "model": {"id": decl.id, "context_window": decl.context_window, "thinking": thinking},
        }
        token = None
        if skill.runner == "agent":
            module = self.env.modules.get(AGENT)
            assert wc is not None
            scratch = self.swarm.paths.runs_dir / str(run_id)
            scratch.mkdir(parents=True, exist_ok=True)
            request["environment"] = worker_environment(config.worker_environment)
            bridged, handler = self.bridged_tools(skill, run_id)
            if bridged:
                token = self.swarm.bridge.grant({t["name"] for t in bridged}, handler)
            request.update(
                tools=[t for t in skill.tools if t != SEARCH_WEB and t not in self.env.modules.tools()],
                bridged_tools=bridged,
                tool_bridge={"url": self.swarm.bridge.url, "token": token} if token else None,
                working_copy=str(wc),
                scratch=str(scratch),
                command_prefix=self.sandbox_prefix(wc, [str(scratch)]),
            )
            fn = module.run
        else:
            fn = self.env.modules.get(MODEL).call
            module = None
        try:
            return self._call_with_time_limit(fn, request, time_limit, module, run_id)
        finally:
            if token:
                self.swarm.bridge.revoke(token)

    def _call_with_time_limit(self, fn: Any, request: dict[str, Any], time_limit: float, module: Any, run_id: int) -> dict[str, Any]:
        box: dict[str, Any] = {}

        def target() -> None:
            try:
                out = fn(request)
                box["out"] = out if isinstance(out, dict) else {"ok": False, "error": "the module returned no result"}
            except Exception as e:
                box["out"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}

        thread = threading.Thread(target=target, daemon=True, name=f"worker-{run_id}")
        thread.start()
        thread.join(time_limit + self.env.config.limits.time_limit_grace)
        if thread.is_alive():
            if module is not None and hasattr(module, "cancel"):
                try:
                    module.cancel(str(run_id))
                except Exception:
                    pass
            return {"ok": False, "outcome": "timeout", "error": f"timed out after {time_limit:g}s"}
        out = box["out"]
        if not out.get("ok"):
            out.setdefault("outcome", "failed")
        return out

    def bridged_tools(self, skill: Skill, run_id: int) -> tuple[list[dict[str, Any]], Any]:
        module_tools = self.env.modules.tools()
        tools: list[dict[str, Any]] = []
        if SEARCH_WEB in skill.tools:
            tools += [SEARCH_WEB_TOOL, FETCH_PAGE_TOOL]
        for name in skill.tools:
            if name in module_tools:
                spec, _ = module_tools[name]
                tools.append({"name": spec.name, "description": spec.description, "parameters": spec.parameters})
        web: Any = self.env.modules.get(WEB_SEARCH) if SEARCH_WEB in skill.tools else None

        def handler(name: str, args: dict[str, Any]) -> Any:
            if name == "search_web":
                return web.search(str(args["query"]), int(args.get("limit") or 8))
            if name == "fetch_page":
                page = web.fetch(str(args["url"]))
                self.db.add_fetched(self.item_id, run_id, str(args["url"]), page["content"])
                return page
            _, module_type = module_tools[name]
            return self.env.modules.get(module_type).call_tool(name, args)

        return tools, handler

    def sandbox_prefix(self, wc: Path, writable: list[str]) -> list[str]:
        try:
            sandbox = self.env.sandbox()
        except ConfigError as e:
            raise Stall(str(e)) from e
        if sandbox is None:
            return []
        # The project's own repository is read-only: a worker that could write its hooks or
        # refs would act through Swarm's own git commands.
        read_only = list(dict.fromkeys([str(wc / PROTECTED_DIR), self.env.repo_path, str(self.env.folder / PROTECTED_DIR)]))
        return list(sandbox.command_prefix(str(wc), writable, read_only))

    # Working copies

    def base_ref(self) -> str:
        vc = self.env.modules.get(VERSION_CONTROL)
        integ = integration_branch(self.top_id())
        return integ if vc.branch_exists(self.env.repo_path, integ) else self.env.main_branch

    def ensure_integration_branch(self) -> str:
        vc = self.env.modules.get(VERSION_CONTROL)
        integ = integration_branch(self.top_id())
        if not vc.branch_exists(self.env.repo_path, integ):
            vc.create_branch(self.env.repo_path, integ, self.env.main_branch)
        return integ

    def prepare_working_copy(self, skill: Skill) -> Path | None:
        if skill.working_copy == "none":
            return None
        vc = self.env.modules.get(VERSION_CONTROL)
        repo = self.env.repo_path
        path = self.swarm.paths.working_copies_dir / str(self.env.repo["id"]) / f"item{self.item_id}-{uuid.uuid4().hex[:8]}"
        self.db.add_working_copy(self.env.repo["id"], self.item_id, str(path))
        leaf = leaf_branch(self.top_id(), self.item_id)
        if skill.working_copy == "branch":
            integ = self.ensure_integration_branch()
            if not vc.branch_exists(repo, leaf):
                vc.create_branch(repo, leaf, integ)
            vc.create_working_copy(repo, str(path), leaf, True)
            facts = self.db.facts(self.item_id)
            for fact in self.env.state(self.state).write_files:
                for f in facts.get(fact) or []:
                    target = path / f["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(f["content"], encoding="utf-8")
        elif skill.working_copy == "item" and vc.branch_exists(repo, leaf):
            vc.create_working_copy(repo, str(path), leaf, False)
        else:
            vc.create_working_copy(repo, str(path), self.base_ref(), False)
        return path

    def discard_working_copy(self, skill: Skill, wc: Path | None, failed: bool) -> None:
        if wc is None:
            return
        vc = self.env.modules.get(VERSION_CONTROL)
        vc.remove_working_copy(self.env.repo_path, str(wc))
        self.db.remove_working_copy(str(wc))
        if failed and skill.working_copy == "branch":
            # A dead implementation worker's half-finished edits are never built on.
            vc.delete_branch(self.env.repo_path, leaf_branch(self.top_id(), self.item_id))

    def commit_and_verify(self, skill: Skill, wc: Path, run_id: int) -> None:
        vc = self.env.modules.get(VERSION_CONTROL)
        repo = self.env.repo_path

        def protected(paths: list[str]) -> list[str]:
            return [p for p in paths if p == PROTECTED_DIR or p.startswith(PROTECTED_DIR + "/")]

        touched = protected(vc.uncommitted_paths(str(wc)))
        if touched:
            raise WorkerFailure(f"the change touches {', '.join(touched)}; workers may not change {PROTECTED_DIR}/")
        title = self.item["title"] or self.item["request"]
        vc.commit(str(wc), f"{title.splitlines()[0][:72]}\n\nSwarm item {self.item_id}, {skill.name}")
        integ = integration_branch(self.top_id())
        leaf = leaf_branch(self.top_id(), self.item_id)
        paths = vc.changed_paths(repo, integ, leaf)
        if protected(paths):
            raise WorkerFailure(f"the change touches {', '.join(protected(paths))}; workers may not change {PROTECTED_DIR}/")
        self.db.set_fact(self.item_id, "change", {"paths": paths, "diff": vc.diff(repo, integ, leaf)[:MAX_DIFF]}, run_id)
        self.db.set_fact(self.item_id, "verification", self.verify(wc), run_id)

    def verify(self, wc: Path) -> dict[str, Any]:
        command = self.env.config.verification
        if not command:
            raise Stall("no verification command is configured for this project; set `verification` in .swarm/config.yaml")
        prefix = self.sandbox_prefix(wc, [])
        args: list[str] | str
        if prefix:
            shell = ["cmd", "/c"] if sys.platform == "win32" else ["sh", "-c"]
            args = [*prefix, *shell, command]
        else:
            args = command
        try:
            proc = subprocess.run(
                args, cwd=wc, shell=not prefix, capture_output=True, text=True,
                env=worker_environment(self.env.config.worker_environment),
                encoding="utf-8", errors="replace", timeout=self.env.config.limits.verification_timeout,
            )
        except subprocess.TimeoutExpired:
            return {"passed": False, "exit_code": None, "output": f"verification timed out: {command}"}
        output = (proc.stdout + proc.stderr)[-MAX_OUTPUT:]
        return {"passed": proc.returncode == 0, "exit_code": proc.returncode, "output": output}

    # Recording results by field type

    def record_result(self, skill: Skill, result: BaseModel, run_id: int, wc: Path | None) -> None:
        for name, spec in skill.fields.items():
            value = getattr(result, name)
            dumped = json.loads(json.dumps(result.model_dump(mode="json")[name]))
            match spec.type:
                case "kind" | "impact" | "title":
                    if spec.type == "impact" and self.item["impact_override"] is not None:
                        self.db.set_fact(self.item_id, name, value, run_id)
                    else:
                        self.db.set_item(self.item_id, **{spec.type: value})
                case "questions":
                    for q in value:
                        self.db.add_question(self.item_id, self.state, q.question, q.options, q.recommended, q.tradeoffs)
                case "findings":
                    kept = []
                    for f in value:
                        ok, reason = check_quote(f.source, f.quote, wc, lambda url: self.db.fetched(self.item_id, url))
                        self.db.add_finding(self.item_id, run_id, name, f.claim, f.source, f.quote, ok, reason)
                        if ok:
                            kept.append({"claim": f.claim, "source": f.source, "quote": f.quote})
                    self.db.set_fact(self.item_id, name, kept, run_id)
                case "children":
                    self.decompose(value)
                case _:
                    self.db.set_fact(self.item_id, name, dumped, run_id)

    def decompose(self, children: list[Any]) -> None:
        opts = self.env.state(self.state).children
        if opts is None:
            raise Stall(f"state {self.state!r} has no `children` options, so it cannot create child items")
        item = self.item
        limit = self.env.config.limits.depth_limit
        if item["depth"] + 1 > limit:
            raise Stall(f"decomposition depth limit reached ({limit})")
        impact = item["impact_override"] or item["impact"]
        common = dict(kind=item["kind"], impact=impact, parent_id=self.item_id, depth=item["depth"] + 1)
        first: int | None = None
        ff = opts.files_first
        facts = self.db.facts(self.item_id)
        if ff and facts.get(ff.fact):
            first = self.db.add_item(item["project_id"], ff.title, ff.state, title=ff.title, **common)
            self.db.set_fact(first, ff.fact, facts[ff.fact])
            for k, v in ff.facts.items():
                self.db.set_fact(first, k, v)
            self.db.set_fact(self.item_id, ff.fact, None)
        created: list[int] = []
        for child in children:
            cid = self.db.add_item(item["project_id"], child.description, opts.state, title=child.title, **common)
            for b in child.blocked_by:
                self.db.add_blocker(cid, created[b])
            if first is not None:
                self.db.add_blocker(cid, first)
            created.append(cid)
        for cid in ([first] if first else []) + created:
            self.swarm.mirror(self.env, cid)

    # Swarm's own actions

    def action_operator(self, opts: dict[str, Any]) -> Any:
        return REST

    def action_wait(self, opts: dict[str, Any]) -> Any:
        r = route(self.env.config.states, self.view(), self.state, self.env.checks)
        return REST if r.target is None else None

    def action_resolve(self, opts: dict[str, Any]) -> Any:
        try:
            judge = self.env.skill(opts["consequential"])
            blind = self.env.skill(opts["blind"])
            match = self.env.skill(opts["match"])
        except KeyError as e:
            raise Stall(f"the resolve action needs a {e.args[0]!r} skill in `with`") from e
        judge_field = _field_of(judge, "boolean")
        judge_reason = next(iter(judge.fields_of_type("text")), None)
        answer_field = _field_of(blind, "text")
        option_field = _field_of(match, "option")
        count = self.env.config.resolution.blind_answers
        for q in self.db.questions(self.item_id, "open"):
            if q["consequential"] or q["blind_answers"]:
                continue  # already judged; waiting for the operator
            options = q["options"]
            verdict = self.run_worker(judge, {
                "question": q["text"], "options": options,
                "recommended": options[q["recommended"]], "tradeoffs": q["tradeoffs"],
            })
            consequential = bool(getattr(verdict, judge_field))
            self.db.update_question(
                q["id"], consequential=int(consequential),
                consequential_reason=getattr(verdict, judge_reason) if judge_reason else None,
            )
            if consequential:
                continue
            answers = []
            for _ in range(count):
                # The blind worker sees the question and the codebase, never the options or the
                # recommendation; the matcher sees the options but not the recommendation.
                answer = getattr(self.run_worker(blind, {"question": q["text"]}), answer_field)
                picked = getattr(self.run_worker(match, {"question": q["text"], "options": options, "blind_answer": answer}), option_field)
                if picked is not None and not 0 <= picked < len(options):
                    picked = None
                answers.append({"answer": answer, "option": picked})
            self.db.update_question(q["id"], blind_answers=answers)
            if all(a["option"] == q["recommended"] for a in answers):
                self.db.settle_question(q["id"], options[q["recommended"]], q["recommended"], "resolution")
        return None

    def action_merge(self, opts: dict[str, Any]) -> Any:
        vc = self.env.modules.get(VERSION_CONTROL)
        repo = self.env.repo_path
        item = self.item
        top = self.top_id()
        integ = self.ensure_integration_branch()
        facts = self.db.facts(self.item_id)
        is_leaf = not self.db.children(self.item_id)
        if is_leaf and not facts.get("merged"):
            leaf = leaf_branch(top, self.item_id)
            if not vc.branch_exists(repo, leaf):
                raise Stall(f"there is no branch {leaf} to merge")
            scratch = self.swarm.paths.working_copies_dir / str(self.env.repo["id"]) / f"merge{self.item_id}-{uuid.uuid4().hex[:8]}"
            title = item["title"] or item["request"]
            result = vc.merge(repo, leaf, integ, str(scratch), f"Merge item {self.item_id}: {title.splitlines()[0][:60]}")
            if not result["merged"]:
                # Sent back for implementation from a fresh branch, told what conflicted.
                vc.delete_branch(repo, leaf)
                self.db.set_fact(self.item_id, "merge_conflict", result["conflicts"])
                self.db.set_fact(self.item_id, "verification", None)
                return None
            vc.delete_branch(repo, leaf)
            self.db.set_fact(self.item_id, "merge_conflict", None)
            self.db.set_fact(self.item_id, "merged", True)
        if item["parent_id"] is not None:
            return None
        # A top-level item waits here for the operator to merge its integration branch.
        hosting = self.env.modules.get(CODE_HOSTING)
        if hosting is not None:
            pr = facts.get("pull_request")
            hosting.push(repo, integ)
            if not pr:
                title = item["title"] or item["request"].splitlines()[0][:72]
                pr = hosting.open_pull_request(repo, integ, self.env.main_branch, title, self.pull_request_body())
                self.db.set_fact(self.item_id, "pull_request", pr)
            merged = hosting.is_merged(repo, str(pr["id"]))
        else:
            merged = vc.is_merged(repo, integ, self.env.main_branch)
        if not merged:
            return REST
        self.db.set_fact(self.item_id, "merged_to_main", True)
        return None

    def pull_request_body(self) -> str:
        item = self.item
        lines = [item["request"], "", f"Swarm item {self.item_id}."]
        kids = self.db.children(self.item_id)
        if kids:
            lines += ["", "Made of:"] + [f"- {c['title'] or c['request']}" for c in kids]
        return "\n".join(lines)


def _field_of(skill: Skill, field_type: str) -> str:
    names = skill.fields_of_type(field_type)
    if not names:
        raise Stall(f"skill {skill.name!r} must have a result field of type {field_type!r} for this action")
    return names[0]


def validate_env(env: Env) -> None:
    """Check that a project's configuration, skills and modules fit together, before running."""
    from swarm.machine import validate_requirements
    from swarm.skills import validate_tools

    validate_tools(env.skills, set(env.modules.tools()))
    for name, s in env.config.states.items():
        validate_requirements(s.requires, where=f"state {name!r}", module_checks=env.checks)
        for step in s.work():
            validate_requirements(step.when, where=f"state {name!r}", module_checks=env.checks)
            skill_names = [step.skill] if step.skill else [v for v in step.with_.values() if isinstance(v, str)]
            for sk in skill_names:
                if sk not in env.skills:
                    raise ConfigError(f"state {name!r} uses skill {sk!r}, which does not exist")
            if step.skill and env.skills[step.skill].fields_of_type("children") and s.children is None:
                raise ConfigError(f"state {name!r} runs {step.skill!r}, which creates children, but has no `children` options")
            if step.action == "resolve":
                for role, ftype in (("consequential", "boolean"), ("blind", "text"), ("match", "option")):
                    sk = step.with_.get(role)
                    if not sk or sk not in env.skills:
                        raise ConfigError(f"state {name!r}: the resolve action needs `with: {{{role}: <skill>}}`")
                    if not env.skills[sk].fields_of_type(ftype):
                        raise ConfigError(f"state {name!r}: skill {sk!r} needs a result field of type {ftype!r}")

