"""Configuration: built-in defaults, the central file, and each project's .swarm/config.yaml.

Each layer overrides the one before it key by key: mappings merge, lists are replaced
whole, so the state machine merges per state. A project may not add module sources,
profiles, model servers or models (ADR 0007).
"""

from __future__ import annotations

import copy
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from swarm.errors import ConfigError
from swarm.modules.contracts import ALL_TYPES, REQUIRED_TYPES

PROJECT_DIR_NAME = ".swarm"
PROJECT_CONFIG_NAME = "config.yaml"
CENTRAL_ONLY_KEYS = ("projects_dir", "module_sources", "profiles", "model_servers", "models")

# Swarm's own actions a step may perform. None is tied to a particular state.
ACTIONS = ("resolve", "operator", "wait", "merge")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelServer(_Strict):
    url: str
    api_key: Any = None
    slots: int = Field(default=1, ge=1)

    @field_validator("api_key")
    @classmethod
    def _secret(cls, v: Any) -> dict[str, str] | None:
        if v is not None and (not isinstance(v, dict) or list(v) != ["env"] or not isinstance(v["env"], str)):
            raise ValueError("api_key names the environment variable the key comes from, {env: NAME}; never the key itself")
        return v


class ModelDecl(_Strict):
    id: str
    servers: list[str] = Field(min_length=1)
    context_window: int = Field(ge=1024)
    thinking: str | None = None


class ModuleChoice(_Strict):
    module: str
    profile: str = "default"


class SkillSettings(_Strict):
    model: str | None = None
    thinking: str | None = None
    time_limit: float | None = None


class Limits(_Strict):
    worker_retries: int = Field(default=2, ge=0)
    validation_retries: int = Field(default=2, ge=0)
    visit_limit: int = Field(default=6, ge=1)
    depth_limit: int = Field(default=3, ge=0)
    poll_interval: float = Field(default=60, ge=0)
    verification_timeout: float = Field(default=1800, gt=0)
    time_limit_grace: float = Field(default=10, ge=0)


class Resolution(_Strict):
    blind_answers: int = Field(default=1, ge=1)


class Step(_Strict):
    skill: str | None = None
    action: str | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    when: list[Any] = Field(default_factory=list)


class FilesFirst(_Strict):
    """Make the first child carry the parent's drafted files, blocking its siblings."""

    fact: str
    title: str
    state: str
    facts: dict[str, Any] = Field(default_factory=dict)


class ChildrenOptions(_Strict):
    state: str
    files_first: FilesFirst | None = None


class StateDef(_Strict):
    steps: list[Step] = Field(default_factory=list)
    skill: str | None = None
    action: str | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    next: list[str] = Field(default_factory=list)
    requires: list[Any] = Field(default_factory=list)
    visit_limit: int | None = Field(default=None, ge=1)
    records_origin: bool = False
    children: ChildrenOptions | None = None
    write_files: list[str] = Field(default_factory=list)

    def work(self) -> list[Step]:
        """The state's steps, with the one-step shorthand expanded."""
        if self.skill or self.action:
            if self.steps:
                raise ValueError("give either steps or skill/action, not both")
            return [Step.model_validate({"skill": self.skill, "action": self.action, "with": self.with_})]
        return self.steps

    @property
    def is_terminal(self) -> bool:
        return not self.work()

    @property
    def waits_for_operator(self) -> bool:
        """Items here rest until the operator answers; the orchestrator never picks them up."""
        return any(step.action == "operator" for step in self.work())


class CommandDef(_Strict):
    state: str
    kind: str | None = None


class Config(_Strict):
    projects_dir: str
    model_servers: dict[str, ModelServer]
    models: dict[str, ModelDecl]
    default_model: str | None
    module_sources: list[str]
    profiles: dict[str, dict[str, dict[str, Any]]]
    modules: dict[str, ModuleChoice | None]
    skills: dict[str, SkillSettings]
    verification: str | None
    worker_environment: list[str]
    limits: Limits
    resolution: Resolution
    kinds: list[str]
    commands: dict[str, CommandDef]
    done_state: str
    rejected_state: str
    states: dict[str, StateDef]

    @field_validator("modules")
    @classmethod
    def _module_types(cls, v: dict[str, ModuleChoice | None]) -> dict[str, ModuleChoice | None]:
        unknown = sorted(set(v) - set(ALL_TYPES))
        if unknown:
            raise ValueError(f"unknown module types: {', '.join(unknown)}")
        return v

    def module_choice(self, module_type: str) -> ModuleChoice | None:
        return self.modules.get(module_type)

    def visit_limit(self, state: str) -> int:
        return self.states[state].visit_limit or self.limits.visit_limit


def deep_merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = deep_merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: not valid YAML: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: must be a mapping")
    return data


def builtin_defaults() -> dict[str, Any]:
    text = resources.files("swarm").joinpath("default_config.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if sys.platform.startswith("linux"):
        data["modules"]["sandbox"] = {"module": "bubblewrap"}
    return data


def project_config_dir(project_folder: Path) -> Path:
    return project_folder / PROJECT_DIR_NAME


def raw_central(central_file: Path) -> dict[str, Any]:
    return deep_merge(builtin_defaults(), _read_yaml(central_file))


def load_config(central_file: Path, project_folder: Path | None = None) -> Config:
    """The effective configuration: for a project when project_folder is given."""
    raw = raw_central(central_file)
    if project_folder is not None:
        project_file = project_config_dir(project_folder) / PROJECT_CONFIG_NAME
        project = _read_yaml(project_file)
        bad = [k for k in CENTRAL_ONLY_KEYS if k in project]
        if bad:
            raise ConfigError(f"{project_file}: {', '.join(bad)} may only be set in the central configuration")
        raw = deep_merge(raw, project)
    # A state set to null is removed, so a configuration can replace the machine.
    raw["states"] = {k: v for k, v in (raw.get("states") or {}).items() if v is not None}
    try:
        config = Config.model_validate(raw)
    except ValidationError as e:
        where = project_folder or central_file
        raise ConfigError(f"configuration for {where} is invalid: {e}") from e
    validate_config(config)
    return config


def validate_config(config: Config) -> None:
    from swarm.machine import validate_requirements

    for t in REQUIRED_TYPES:
        if config.module_choice(t) is None:
            raise ConfigError(f"module type {t} is required but no module is configured for it")
    for name, model in config.models.items():
        for server in model.servers:
            if server not in config.model_servers:
                raise ConfigError(f"model {name!r} names unknown model server {server!r}")
    if config.default_model is not None and config.default_model not in config.models:
        raise ConfigError(f"default_model {config.default_model!r} is not a declared model")
    for skill, s in config.skills.items():
        if s.model is not None and s.model not in config.models:
            raise ConfigError(f"skill {skill!r} uses undeclared model {s.model!r}")

    states = config.states
    for role, name in (("done_state", config.done_state), ("rejected_state", config.rejected_state)):
        if name not in states:
            raise ConfigError(f"{role} is {name!r}, which is not a state")
    for command, c in config.commands.items():
        if c.state not in states:
            raise ConfigError(f"command {command!r} puts items in {c.state!r}, which is not a state")
        if c.kind is not None and c.kind not in config.kinds:
            raise ConfigError(f"command {command!r} sets kind {c.kind!r}, which is not in kinds")
    for name, s in states.items():
        where = f"state {name!r}"
        try:
            steps = s.work()
        except ValueError as e:
            raise ConfigError(f"{where}: {e}") from e
        if not s.requires:
            raise ConfigError(f"{where} has no requirements; every state needs at least one")
        validate_requirements(s.requires, where=where)
        for target in s.next:
            if target != "origin" and target not in states:
                raise ConfigError(f"{where} leads to unknown state {target!r}")
        if steps and not s.next:
            raise ConfigError(f"{where} has work but leads nowhere")
        for step in steps:
            if bool(step.skill) == bool(step.action):
                raise ConfigError(f"{where}: each step names exactly one skill or action")
            if step.action and step.action not in ACTIONS:
                raise ConfigError(f"{where}: unknown action {step.action!r}; expected one of {', '.join(ACTIONS)}")
            if step.action == "operator" and len(steps) > 1:
                raise ConfigError(f"{where}: the operator action must be the state's only step")
            validate_requirements(step.when, where=f"{where}, step {step.skill or step.action}")
        if s.children:
            for target in [s.children.state] + ([s.children.files_first.state] if s.children.files_first else []):
                if target not in states:
                    raise ConfigError(f"{where}: children enter unknown state {target!r}")
