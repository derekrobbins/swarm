"""Skills: the instructions for one job, with the settings that keep it narrow.

A skill is a Markdown file whose YAML front matter declares how its worker runs:

    ---
    runs_on: agent           # agent (a session in a working copy) or model (one call)
    model: small             # optional; configuration and then default_model otherwise
    thinking: low            # optional
    tools: [read_files]      # abstract tool names, or tools a module supplies
    time_limit: 600          # seconds
    working_copy: base       # agent only: base, item or branch
    ---
    The instructions.

What a worker is shown and what it returns are not part of the skill: the step that runs
it names the facts it `reads` and `writes`, and the state machine's facts table defines
each fact once.

Skills are taken from Swarm's built-in set, then the central skills directory, then the
project's .swarm/skills directory; a later file of the same name replaces an earlier one.
Skills are never part of a module.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swarm.errors import ConfigError
from swarm.modules.contracts import ABSTRACT_TOOLS

RunsOn = Literal["agent", "model"]
WorkingCopyKind = Literal["none", "base", "item", "branch"]


class _Front(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runs_on: RunsOn
    model: str | None = None
    thinking: str | None = None
    tools: list[str] = Field(default_factory=list)
    time_limit: float = Field(default=600, gt=0)
    working_copy: WorkingCopyKind | None = None
    description: str = ""


@dataclass
class Skill:
    name: str
    path: Path
    runs_on: RunsOn
    instructions: str
    tools: list[str]
    time_limit: float
    working_copy: WorkingCopyKind
    model: str | None = None
    thinking: str | None = None


def parse_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    name = path.stem
    if not text.startswith("---"):
        raise ConfigError(f"skill {path}: must start with YAML front matter between --- lines")
    try:
        _, front, body = text.split("---", 2)
        data = yaml.safe_load(front) or {}
    except (ValueError, yaml.YAMLError) as e:
        raise ConfigError(f"skill {path}: {e}") from e
    if isinstance(data, dict) and {"inputs", "result"} & set(data):
        raise ConfigError(f"skill {path}: what a worker reads and writes belongs to the step that runs the "
                          "skill (`reads:` and `writes:`), with each fact defined in the facts table")
    try:
        fm = _Front.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"skill {path}: {e}") from e
    working_copy: WorkingCopyKind = fm.working_copy or ("base" if fm.runs_on == "agent" else "none")
    if fm.runs_on == "model":
        if fm.tools:
            raise ConfigError(f"skill {path}: a model skill is one call and cannot have tools")
        if working_copy != "none":
            raise ConfigError(f"skill {path}: a model skill has no working copy")
    elif working_copy == "none":
        raise ConfigError(f"skill {path}: an agent skill needs a working copy: base, item or branch")
    return Skill(
        name=name,
        path=path,
        runs_on=fm.runs_on,
        instructions=body.strip(),
        tools=fm.tools,
        time_limit=fm.time_limit,
        working_copy=working_copy,
        model=fm.model,
        thinking=fm.thinking,
    )


def builtin_skills_dir() -> Path:
    return Path(str(resources.files("swarm").joinpath("skills")))


def load_skills(dirs: list[Path]) -> dict[str, Skill]:
    skills: dict[str, Skill] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.md")):
            skills[path.stem] = parse_skill(path)
    return skills


def validate_tools(skills: dict[str, Skill], module_tools: set[str]) -> None:
    for skill in skills.values():
        for tool in skill.tools:
            if tool not in ABSTRACT_TOOLS and tool not in module_tools:
                raise ConfigError(
                    f"skill {skill.name!r} names tool {tool!r}, which is neither one of "
                    f"{', '.join(ABSTRACT_TOOLS)} nor supplied by a configured module"
                )
