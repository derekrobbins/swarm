"""Skills: the instructions for one job, with the settings that keep it narrow.

A skill is a Markdown file whose YAML front matter declares how its worker runs:

    ---
    runner: agent            # agent (a session in a working copy) or model (one call)
    model: small             # optional; configuration and then default_model otherwise
    thinking: low            # optional
    tools: [read_files]      # abstract tool names, or tools a module supplies
    time_limit: 600          # seconds
    working_copy: base       # agent only: base, item or branch
    inputs: [request, description, parent.spec]
    result:
      description: {type: text, description: The full intended behaviour.}
    ---
    The instructions.

Skills are taken from Swarm's built-in set, then the central skills directory, then the
project's .swarm/skills directory; a later file of the same name replaces an earlier one.
Skills are never part of a module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swarm.errors import ConfigError
from swarm.modules.contracts import ABSTRACT_TOOLS
from swarm.results import FieldSpec, build_schema, parse_fields

Runner = Literal["agent", "model"]
WorkingCopyKind = Literal["none", "base", "item", "branch"]


class _Front(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runner: Runner
    model: str | None = None
    thinking: str | None = None
    tools: list[str] = Field(default_factory=list)
    time_limit: float = Field(default=600, gt=0)
    working_copy: WorkingCopyKind | None = None
    inputs: list[str] = Field(default_factory=list)
    result: dict[str, Any]
    description: str = ""


@dataclass
class Skill:
    name: str
    path: Path
    runner: Runner
    instructions: str
    tools: list[str]
    time_limit: float
    working_copy: WorkingCopyKind
    inputs: list[str]
    fields: dict[str, FieldSpec]
    model: str | None = None
    thinking: str | None = None
    _schemas: dict[tuple[str, ...], type[BaseModel]] = field(default_factory=dict, repr=False)

    def schema(self, kinds: list[str]) -> type[BaseModel]:
        key = tuple(kinds)
        if key not in self._schemas:
            self._schemas[key] = build_schema(self.name, self.fields, kinds)
        return self._schemas[key]

    def fields_of_type(self, field_type: str) -> list[str]:
        return [n for n, f in self.fields.items() if f.type == field_type]


def parse_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    name = path.stem
    if not text.startswith("---"):
        raise ConfigError(f"skill {path}: must start with YAML front matter between --- lines")
    try:
        _, front, body = text.split("---", 2)
        data = yaml.safe_load(front) or {}
        fm = _Front.model_validate(data)
    except (ValueError, yaml.YAMLError, ValidationError) as e:
        raise ConfigError(f"skill {path}: {e}") from e
    working_copy: WorkingCopyKind = fm.working_copy or ("base" if fm.runner == "agent" else "none")
    if fm.runner == "model":
        if fm.tools:
            raise ConfigError(f"skill {path}: a model skill is one call and cannot have tools")
        if working_copy != "none":
            raise ConfigError(f"skill {path}: a model skill has no working copy")
    elif working_copy == "none":
        raise ConfigError(f"skill {path}: an agent skill needs a working copy: base, item or branch")
    fields = parse_fields(fm.result, where=f"skill {path}")
    if not fields:
        raise ConfigError(f"skill {path}: result must declare at least one field")
    return Skill(
        name=name,
        path=path,
        runner=fm.runner,
        instructions=body.strip(),
        tools=fm.tools,
        time_limit=fm.time_limit,
        working_copy=working_copy,
        inputs=fm.inputs,
        fields=fields,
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
