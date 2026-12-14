"""Skills: the instructions for one job, with the settings that keep it narrow.

A skill is a Markdown file whose YAML front matter declares how its worker runs:

    ---
    tools: [read_files]      # abstract tool names, or tools a module supplies
    time_limit: 600          # seconds (required)
    working_copy: base       # none, base, item or branch (required)
    ---
    The instructions.

What a worker is shown and what it returns are not part of the skill: the step that runs
it names the facts it `reads` and `writes`, and the state machine's facts table defines
each fact once. Nor does a skill choose its model: the step names its `models` and
`thinking`, or the configuration's `skills:` settings do.

Skills are taken from the directories the configuration's `skill_sources` names, in order;
a later file of the same name replaces an earlier one. Swarm's own code holds no skills,
and skills are never part of a module.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swarm.errors import ConfigError
from swarm.modules.contracts import ABSTRACT_TOOLS, EDIT_FILES, READ_FILES, RUN_COMMANDS

WorkingCopyKind = Literal["none", "base", "item", "branch"]
NEEDS_A_REPOSITORY = (READ_FILES, EDIT_FILES, RUN_COMMANDS)


class _Front(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tools: list[str] = Field(default_factory=list)
    time_limit: float = Field(gt=0)
    working_copy: WorkingCopyKind
    description: str = ""


@dataclass
class Skill:
    name: str
    path: Path
    instructions: str
    tools: list[str]
    time_limit: float
    working_copy: WorkingCopyKind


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
    if isinstance(data, dict) and "runs_on" in data:
        raise ConfigError(f"skill {path}: every worker runs through the harness; remove runs_on")
    if isinstance(data, dict) and {"model", "thinking"} & set(data):
        raise ConfigError(f"skill {path}: a skill does not choose its model; "
                          "set models/thinking on the step or under skills: in the configuration")
    try:
        fm = _Front.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"skill {path}: {e}") from e
    if fm.working_copy == "none":
        repository_tools = [t for t in fm.tools if t in NEEDS_A_REPOSITORY]
        if repository_tools:
            raise ConfigError(f"skill {path}: a skill with no working copy cannot use {', '.join(repository_tools)}")
    return Skill(
        name=name,
        path=path,
        instructions=body.strip(),
        tools=fm.tools,
        time_limit=fm.time_limit,
        working_copy=fm.working_copy,
    )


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
