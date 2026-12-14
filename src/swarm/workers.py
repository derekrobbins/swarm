"""What a worker needs besides its skill: a model, a time limit Swarm enforces, and the tools
it reaches through the tool bridge."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from swarm.bridge import FETCH_PAGE_TOOL, SEARCH_WEB_TOOL
from swarm.config import Config, ModelDecl
from swarm.db import Db
from swarm.modules.contracts import SEARCH_WEB, WEB_SEARCH
from swarm.project import ProjectContext
from swarm.skills import Skill

ToolHandler = Callable[[str, dict[str, Any]], Any]


@dataclass(frozen=True)
class ModelChoice:
    name: str
    model: ModelDecl
    thinking: str | None
    time_limit: float


def choose_model(config: Config, skill: Skill) -> ModelChoice | None:
    """Configuration for the skill first, then the skill's own choice, then the default model."""
    settings = config.skills.get(skill.name)
    name = (settings.model if settings else None) or skill.model or config.default_model
    if name is None or name not in config.models:
        return None
    model = config.models[name]
    return ModelChoice(
        name=name,
        model=model,
        thinking=(settings.thinking if settings else None) or skill.thinking or model.thinking,
        time_limit=(settings.time_limit if settings else None) or skill.time_limit,
    )


@dataclass(frozen=True)
class Assignment:
    """One worker's job, the same for every attempt at it."""

    skill: Skill
    model: ModelChoice
    inputs: str
    schema: type[BaseModel]


def validation_feedback(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "(result)"
        lines.append(f"- {loc}: {err['msg']}")
    return "Your result did not match the required schema:\n" + "\n".join(lines)


def call_with_time_limit(fn: Callable[[dict[str, Any]], Any], request: dict[str, Any], time_limit: float,
                         grace: float, cancel: Callable[[str], None] | None) -> dict[str, Any]:
    """Call a module, ending the run if it outlives its time limit plus grace."""
    outcome: dict[str, Any] = {}
    run_id = request["run_id"]

    def target() -> None:
        try:
            out = fn(request)
            outcome["out"] = out if isinstance(out, dict) else {"ok": False, "error": "the module returned no result"}
        except Exception as e:
            outcome["out"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    thread = threading.Thread(target=target, daemon=True, name=f"worker-{run_id}")
    thread.start()
    thread.join(time_limit + grace)
    if thread.is_alive():
        if cancel is not None:
            try:
                cancel(run_id)
            except Exception:
                pass
        return {"ok": False, "outcome": "timeout", "error": f"timed out after {time_limit:g}s"}
    out = outcome["out"]
    if not out.get("ok"):
        out.setdefault("outcome", "failed")
    return out


def bridged_tools(project: ProjectContext, db: Db, item_id: int, skill: Skill, run_id: int) -> tuple[list[dict[str, Any]], ToolHandler]:
    """The tools a worker reaches through the bridge, and the handler that serves them.
    Fetched pages are kept, so findings quoting them can be checked."""
    module_tools = project.modules.tools()
    tools: list[dict[str, Any]] = []
    if SEARCH_WEB in skill.tools:
        tools += [SEARCH_WEB_TOOL, FETCH_PAGE_TOOL]
    for name in skill.tools:
        if name in module_tools:
            spec, _ = module_tools[name]
            tools.append({"name": spec.name, "description": spec.description, "parameters": spec.parameters})
    web: Any = project.modules.get(WEB_SEARCH) if SEARCH_WEB in skill.tools else None

    def handler(name: str, args: dict[str, Any]) -> Any:
        if name == SEARCH_WEB_TOOL["name"]:
            return web.search(str(args["query"]), int(args.get("limit") or 8))
        if name == FETCH_PAGE_TOOL["name"]:
            page = web.fetch(str(args["url"]))
            db.add_fetched(item_id, run_id, str(args["url"]), page["content"])
            return page
        _, module_type = module_tools[name]
        return project.modules.get(module_type).call_tool(name, args)

    return tools, handler


def direct_tools(project: ProjectContext, skill: Skill) -> list[str]:
    """The abstract tools the Agent module provides itself (the rest go through the bridge)."""
    module_tools = project.modules.tools()
    return [t for t in skill.tools if t != SEARCH_WEB and t not in module_tools]


def scratch_dir(runs_dir: Path, run_id: int) -> Path:
    path = runs_dir / str(run_id)
    path.mkdir(parents=True, exist_ok=True)
    return path
