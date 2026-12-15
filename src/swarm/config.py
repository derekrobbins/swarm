"""Configuration: the central file, the state machine it names, and each project's
.swarm/config.yaml.

The central configuration is the whole configuration: nothing lies under it, and a setting
it leaves out is an error, not a value hidden in Swarm's code (ADR 0012). The state machine
(kinds, facts, commands and states) is a file of its own, named by the central file's
`state_machine` (ADR 0015); each key lives in exactly one of the two. A project's file
overrides them key by key: mappings merge, lists are replaced whole, so the state machine
merges per state. A project may not add module sources, profiles, model servers or models,
nor choose its own state machine (ADR 0007).

Swarm holds no particular state, skill or module: the configuration names where skills and
modules are found, as directories or as an installed package's directory.
"""

from __future__ import annotations

import copy
import importlib.util
import ipaddress
import sys
from collections.abc import Hashable
from importlib import resources
from pathlib import Path
from string import Formatter
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from swarm.errors import ConfigError
from swarm.modules.contracts import ALL_TYPES, VERSION_CONTROL
from swarm.facts import FactDef, check_fact

PROJECT_DIR_NAME = ".swarm"
PROJECT_CONFIG_NAME = "config.yaml"
PROJECT_MACHINE_NAME = "machine.yaml"
PACKAGE_PREFIX = "package:"
CENTRAL_ONLY_KEYS = ("projects_dir", "module_sources", "profiles", "model_servers", "models", "state_machine", "web")
# The state machine: the keys its own file holds, and the only ones it may.
MACHINE_KEYS = ("kinds", "facts", "commands", "states")

# Swarm's own actions a step may perform. None is tied to a particular state, skill or fact.
ACTIONS = (
    "wait", "set_facts", "record_change", "verify", "merge_branch", "publish", "await_merge",
    "send_back", "create_children", "note",
)

# Commands that act on Swarm itself rather than on the state machine; configuration
# defines every other command.
BUILTIN_COMMANDS = ("init", "new", "remove", "run", "status", "history", "retry", "impact", "module-test")

# What a step may read besides facts.
ITEM_PROPERTIES = ("request", "title", "kind", "impact", "state")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelServer(_Strict):
    url: str
    api_key: Any = None
    slots: int = Field(ge=1)  # how many workers it runs at once

    @field_validator("api_key")
    @classmethod
    def _secret(cls, v: Any) -> dict[str, str] | None:
        if v is not None and (not isinstance(v, dict) or list(v) != ["env"] or not isinstance(v["env"], str)):
            raise ValueError("api_key names the environment variable the key comes from, {env: NAME}; never the key itself")
        return v


class Web(_Strict):
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    token: Any = None

    @field_validator("token")
    @classmethod
    def _secret(cls, v: Any) -> dict[str, str] | None:
        if v is not None and (not isinstance(v, dict) or list(v) != ["env"] or not isinstance(v["env"], str)):
            raise ValueError("token names the environment variable the token comes from, {env: NAME}; never the token itself")
        return v


def is_loopback(host: str) -> bool:
    """Whether `host` names only this machine: `localhost` or a loopback address."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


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
    worker_retries: int = Field(ge=0)
    validation_retries: int = Field(ge=0)
    visit_limit: int = Field(ge=1)
    depth_limit: int = Field(ge=0)
    poll_interval: float = Field(ge=0)
    verification_timeout: float = Field(gt=0)
    time_limit_grace: float = Field(ge=0)


def _names(v: Any) -> Any:
    """One model's name is a list of one."""
    return [v] if isinstance(v, str) else v


def _given_options(v: Any) -> Any:
    """An option set to null is not given, so a configuration can unset one it merges over;
    options set to null are none."""
    if v is None:
        return {}
    return {k: value for k, value in v.items() if value is not None} if isinstance(v, dict) else v


class Step(_Strict):
    skill: str | None = None
    action: str | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    requires: list[Any] = Field(default_factory=list)
    reads: list[str] = Field(default_factory=list)  # what the worker is shown
    writes: list[str] = Field(default_factory=list)  # the facts the worker returns
    models: list[str] = Field(default_factory=list)  # the models its worker may run on, in order of preference
    thinking: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)  # per-run options its harness declares

    @field_validator("models", mode="before")
    @classmethod
    def _one_model(cls, v: Any) -> Any:
        return _names(v)

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, v: Any) -> Any:
        return _given_options(v)


class Attention(_Strict):
    """What the operator is to do outside Swarm for an item resting in the state."""

    text: str = Field(min_length=1)
    shows: list[str] = Field(default_factory=list)


class StateDef(_Strict):
    steps: list[Step] = Field(default_factory=list)
    skill: str | None = None
    action: str | None = None
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    reads: list[str] = Field(default_factory=list)
    writes: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    thinking: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    next: list[str] = Field(default_factory=list)
    requires: list[Any] = Field(default_factory=list)
    visit_limit: int | None = Field(default=None, ge=1)
    records_origin: bool = False
    write_files: list[str] = Field(default_factory=list)
    attention: Attention | None = None

    @field_validator("models", mode="before")
    @classmethod
    def _one_model(cls, v: Any) -> Any:
        return _names(v)

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, v: Any) -> Any:
        return _given_options(v)

    def work(self) -> list[Step]:
        """The state's steps, with the one-step shorthand expanded."""
        if self.skill or self.action:
            if self.steps:
                raise ValueError("give either steps or skill/action, not both")
            return [Step.model_validate({
                "skill": self.skill, "action": self.action, "with": self.with_, "reads": self.reads, "writes": self.writes,
                "models": self.models, "thinking": self.thinking, "options": self.options,
            })]
        if self.reads or self.writes or self.models or self.thinking or self.options:
            raise ValueError("reads, writes, models, thinking and options belong on a step")
        return self.steps

    @property
    def is_terminal(self) -> bool:
        return not self.work()


class CreateEffect(_Strict):
    """Create an item, from the command's text, in a state."""

    state: str
    kind: str | None = None


class SetEffect(_Strict):
    """Set a fact on an item in one of `states`, from free text or one of its choices, and wake it."""

    fact: str
    states: list[str] = Field(min_length=1)
    choices: str | None = None  # the fact holding the list the operator may choose from
    shows: list[str] = Field(default_factory=list)  # facts `status` shows for items waiting on this command


class MoveEffect(_Strict):
    """Move an item, and optionally its unfinished descendants, to a state, setting facts."""

    state: str
    facts: dict[str, Any] = Field(default_factory=dict)
    descendants: bool = False


class CommandDef(_Strict):
    help: str = ""
    create: CreateEffect | None = None
    set: SetEffect | None = None
    move: MoveEffect | None = None

    @property
    def effect(self) -> CreateEffect | SetEffect | MoveEffect:
        effects = [e for e in (self.create, self.set, self.move) if e is not None]
        if len(effects) != 1:
            raise ValueError("a command does exactly one of create, set or move")
        return effects[0]


class Config(_Strict):
    projects_dir: str
    model_servers: dict[str, ModelServer]
    models: dict[str, ModelDecl]
    default_model: str | None
    state_machine: str
    web: Web | None
    skill_sources: list[str]
    module_sources: list[str]
    profiles: dict[str, dict[str, dict[str, Any]]]
    modules: dict[str, ModuleChoice | None]
    skills: dict[str, SkillSettings]
    verification: str | None
    worker_environment: list[str]
    limits: Limits
    kinds: list[str]
    facts: dict[str, FactDef]
    commands: dict[str, CommandDef]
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

    def creating_facts(self) -> dict[str, FactDef]:
        """The facts whose values become child items."""
        return {n: f for n, f in self.facts.items() if f.creates is not None}


def deep_merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = deep_merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


class _DuplicateKey(Exception):
    def __init__(self, key: Any, first: int, second: int):
        super().__init__(f"{key} is written twice (lines {first} and {second}); only one can count, so remove the other")


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that refuses a key written twice in one mapping, which YAML readers
    otherwise settle silently by keeping the last. Keys a merge key (`<<`) brings in may
    still be overridden."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: dict[Any, int] = {}
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                continue  # the safe loader refuses it with its own message
            line = key_node.start_mark.line + 1
            if key in seen:
                raise _DuplicateKey(key, seen[key], line)
            seen[key] = line
        return super().construct_mapping(node, deep=deep)


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except _DuplicateKey as e:
        raise ConfigError(f"{path}: {e}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: not valid YAML: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: must be a mapping")
    return data


def _layer(path: Path) -> dict[str, Any]:
    """One configuration file, with what it says for this platform merged over the rest of it."""
    data = _read_yaml(path)
    platforms = data.pop("platforms", None) or {}
    if not isinstance(platforms, dict):
        raise ConfigError(f"{path}: platforms must be a mapping from a platform's name to its settings")
    for name, settings in platforms.items():
        if sys.platform.startswith(str(name)):
            if not isinstance(settings or {}, dict):
                raise ConfigError(f"{path}: platforms: {name} must be a mapping of the settings for that platform")
            data = deep_merge(data, settings or {})
    return data


def source_dirs(sources: list[str], config_dir: Path | None = None, project: Path | None = None) -> list[Path]:
    """The directories a list of sources names. A source is a path that may start from a
    place named in braces, {config_dir} and {project} where they exist for it, or an
    installed package's directory, package:<package>/<path>."""
    places = {"config_dir": config_dir, "project": project}
    known = {name: str(path) for name, path in places.items() if path is not None}
    dirs: list[Path] = []
    for source in sources:
        check_source(source)
        if source.startswith(PACKAGE_PREFIX):
            dirs.append(_package_dir(source))
            continue
        try:
            dirs.append(Path(source.format_map(known)).expanduser())
        except (KeyError, IndexError, ValueError) as e:
            names = ", ".join("{" + name + "}" for name in known) or "no place"
            raise ConfigError(f"source {source!r} names a place Swarm does not know here; it may name {names}") from e
    return dirs


def check_source(source: str) -> None:
    """Refuse a source naming a place that no longer exists."""
    try:
        places = [field for _, field, _, _ in Formatter().parse(source) if field is not None]
    except ValueError:
        return  # malformed; source_dirs says what it may name
    if "defaults" in places:
        raise ConfigError("{defaults} is gone; name an installed package's directory as package:<package>/<path>")


def _package_dir(source: str) -> Path:
    """The directory package:<package>/<path> names: one inside a package installed as a
    directory on disk."""
    name, _, rest = source.removeprefix(PACKAGE_PREFIX).partition("/")
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError) as e:
        raise ConfigError(f"source {source!r}: no installed package {name!r}") from e
    if spec is None:
        raise ConfigError(f"source {source!r}: no installed package {name!r}")
    # A regular package on disk: not a single-file module, a namespace package or a zip.
    root = resources.files(name) if spec.submodule_search_locations is not None and spec.origin else None
    if not isinstance(root, Path) or not root.is_dir():
        raise ConfigError(f"source {source!r}: {name!r} is not a package installed as a directory")
    inside = Path(rest)
    if inside.is_absolute() or ".." in inside.parts:
        raise ConfigError(f"source {source!r}: a package's path stays inside it")
    path = root / inside
    if not path.is_dir():
        raise ConfigError(f"source {source!r}: package {name!r} has no directory {rest!r}")
    return path


def project_config_dir(project_folder: Path) -> Path:
    return project_folder / PROJECT_DIR_NAME


def raw_central(central_file: Path) -> dict[str, Any]:
    """The central configuration as written, with what it says for this platform merged in."""
    if not central_file.is_file():
        raise ConfigError(f"no configuration at {central_file}; run `swarm init` to start from the included one")
    return _layer(central_file)


def machine_file(value: Any, central_file: Path) -> Path:
    """The file `state_machine` names: a path that may start from {config_dir} or ~, or is
    relative to the central configuration's directory. Never an installed package's file."""
    if not isinstance(value, str):
        raise ConfigError("state_machine must name a file")
    if value.startswith(PACKAGE_PREFIX):
        raise ConfigError("state_machine names a file, not an installed package's: copy the state machine into "
                          "your configuration directory and name it there (ADR 0015)")
    config_dir = central_file.parent.absolute()
    try:
        path = Path(value.format_map({"config_dir": str(config_dir)})).expanduser()
    except (KeyError, IndexError, ValueError) as e:
        raise ConfigError(f"state_machine {value!r} names a place Swarm does not know here; "
                          "it may start from {config_dir}") from e
    path = config_dir / path  # an absolute path stays as it is
    if not path.exists():
        raise ConfigError(f"state_machine names {path}, which does not exist")
    if not path.is_file():
        raise ConfigError(f"state_machine names {path}, which is not a file")
    return path


def _machine_layer(path: Path, *, project: bool = False) -> dict[str, Any]:
    """One state machine file, with what it says for this platform merged in. It holds the
    state machine and nothing else."""
    data = _layer(path)
    if project:
        bad = [k for k in CENTRAL_ONLY_KEYS if k in data]
        if bad:
            raise ConfigError(f"{path}: {', '.join(bad)} may only be set in the central configuration")
    other = sorted(k for k in data if k not in MACHINE_KEYS)
    if other:
        raise ConfigError(f"{path}: {', '.join(other)} {_belong(other)} in the configuration, not the state machine, "
                          "which holds only kinds, facts, commands, states and platforms")
    return data


def _belong(keys: list[str]) -> str:
    return "belongs" if len(keys) == 1 else "belong"


def _held(data: dict[str, Any]) -> list[str]:
    """The state machine's keys a configuration file holds, in their order."""
    return [k for k in MACHINE_KEYS if k in data]


def load_config(central_file: Path, project_folder: Path | None = None) -> Config:
    """The effective configuration: for a project when project_folder is given."""
    raw = raw_central(central_file)
    held = _held(raw)
    if held:
        raise ConfigError(
            f"{central_file} holds {', '.join(held)}, which now {_belong(held)} to the state machine in a file of "
            f"its own (ADR 0015). Move {'it' if len(held) == 1 else 'them'}, with any under platforms:, to "
            f"{central_file.parent / 'machine.yaml'} and add "
            f'state_machine: "{{config_dir}}/machine.yaml" to {central_file}, or run `swarm init --force` to copy '
            "the included configuration and state machine, keeping your files as .bak")
    _check_whole(central_file, raw)
    machine_path = machine_file(raw["state_machine"], central_file)
    machine = _machine_layer(machine_path)
    lacking = [k for k in MACHINE_KEYS if k not in machine]
    if lacking:
        raise ConfigError(f"{machine_path} lacks {', '.join(lacking)}: "
                          "a state machine gives its kinds, facts, commands and states")
    raw = {**raw, **machine}
    if project_folder is not None:
        project_file = project_config_dir(project_folder) / PROJECT_CONFIG_NAME
        project_machine_file = project_config_dir(project_folder) / PROJECT_MACHINE_NAME
        project = _layer(project_file)
        bad = [k for k in CENTRAL_ONLY_KEYS if k in project]
        if bad:
            raise ConfigError(f"{project_file}: {', '.join(bad)} may only be set in the central configuration")
        held = _held(project)
        if held:
            raise ConfigError(f"{project_file}: {', '.join(held)} {_belong(held)} in the project's state machine, "
                              f"{project_machine_file}")
        raw = deep_merge(raw, project)
        if project_machine_file.is_file():
            raw = deep_merge(raw, _machine_layer(project_machine_file, project=True))
    # A state, fact or command set to null is removed, so a configuration can replace the machine.
    for key in ("states", "facts", "commands"):
        if isinstance(raw.get(key), dict):
            raw[key] = {k: v for k, v in raw[key].items() if v is not None}
    where = project_folder or central_file
    modules = raw.get("modules") or {}
    if not isinstance(modules, dict):
        raise ConfigError(f"configuration for {where}: modules must be a mapping from a module type to its module")
    if "agent" in modules:
        raise ConfigError("the agent module type is now harness")
    if "model" in modules:
        raise ConfigError("the model module type is gone; every worker runs through the harness")
    for key in ("skill_sources", "module_sources"):
        sources = raw.get(key) or []
        if not isinstance(sources, list):
            raise ConfigError(f"configuration for {where}: {key} must be a list of sources")
        for source in sources:
            if isinstance(source, str):
                check_source(source)
    try:
        config = Config.model_validate(raw)
    except ValidationError as e:
        raise ConfigError(f"configuration for {where} is invalid: {e}") from e
    validate_config(config)
    return config


def _check_whole(central_file: Path, raw: dict[str, Any]) -> None:
    """Refuse a central file that is not a whole configuration, such as one written for a swarm
    that still had settings of its own under it, with the way to a whole one."""
    missing = sorted(name for name, field in Config.model_fields.items()
                     if field.is_required() and name not in raw and name not in MACHINE_KEYS)
    if missing == ["state_machine"]:
        raise ConfigError(f"{central_file} lacks state_machine: name the file holding the state machine, such as "
                          'state_machine: "{config_dir}/machine.yaml"')
    if missing == ["web"]:
        raise ConfigError(f'{central_file} lacks web: add "web: null" to leave the web UI off, or '
                          '"web: {host: 127.0.0.1, port: 8377}" to have swarm run serve it (ADR 0016)')
    if missing:
        raise ConfigError(
            f"{central_file} lacks {', '.join(missing)}: the central configuration is now the whole configuration. "
            "Move this file aside, run `swarm init` to copy the included configuration, then re-apply your own "
            "settings (such as model_servers, models, default_model, modules and profiles) to the new copy")


def validate_config(config: Config) -> None:
    from swarm.machine import validate_requirements

    if config.module_choice(VERSION_CONTROL) is None:  # every machine keeps its work in a repository
        raise ConfigError(f"module type {VERSION_CONTROL} is required but no module is configured for it")
    for name, model in config.models.items():
        for server in model.servers:
            if server not in config.model_servers:
                raise ConfigError(f"model {name!r} names unknown model server {server!r}")
    if config.default_model is not None and config.default_model not in config.models:
        raise ConfigError(f"default_model {config.default_model!r} is not a declared model")
    for skill, s in config.skills.items():
        if s.model is not None and s.model not in config.models:
            raise ConfigError(f"skill {skill!r} uses undeclared model {s.model!r}")

    if config.web is not None and config.web.token is None and not is_loopback(config.web.host):
        raise ConfigError(f"web: host {config.web.host!r} is not the loopback address, so anyone who can reach it "
                          "acts as the operator; name a token, such as token: {env: SWARM_WEB_TOKEN}")

    states = config.states
    for name, fact in config.facts.items():
        check_fact(config, name, fact)
    for command, c in config.commands.items():
        _check_command(config, command, c)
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
        for fact in s.write_files:
            _check_fact(config, fact, f"{where}: write_files")
        if s.attention is not None:
            if not steps:
                raise ConfigError(f"state {name!r} is terminal, so no item waits there for the operator; "
                                  "attention belongs on a state with work")
            for fact in s.attention.shows:
                _check_fact(config, fact, f"{where}: attention")
        for step in steps:
            _check_step(config, where, step)


def _check_fact(config: Config, name: str, where: str) -> FactDef:
    if name not in config.facts:
        raise ConfigError(f"{where} names fact {name!r}, which is not in the facts table")
    return config.facts[name]


def _check_command(config: Config, command: str, c: CommandDef) -> None:
    where = f"command {command!r}"
    if command in BUILTIN_COMMANDS:
        raise ConfigError(f"{where} is built in and cannot be configured")
    try:
        effect = c.effect
    except ValueError as e:
        raise ConfigError(f"{where}: {e}") from e
    if isinstance(effect, CreateEffect):
        if effect.state not in config.states:
            raise ConfigError(f"{where} puts items in {effect.state!r}, which is not a state")
        if effect.kind is not None and effect.kind not in config.kinds:
            raise ConfigError(f"{where} sets kind {effect.kind!r}, which is not in kinds")
    elif isinstance(effect, SetEffect):
        _check_fact(config, effect.fact, where)
        for f in ([effect.choices] if effect.choices else []) + effect.shows:
            _check_fact(config, f, where)
        for st in effect.states:
            if st not in config.states:
                raise ConfigError(f"{where} acts on items in {st!r}, which is not a state")
    else:
        if effect.state not in config.states:
            raise ConfigError(f"{where} moves items to {effect.state!r}, which is not a state")
        for f in effect.facts:
            _check_fact(config, f, where)


def _check_step(config: Config, where: str, step: Step) -> None:
    from swarm.machine import validate_requirements

    if bool(step.skill) == bool(step.action):
        raise ConfigError(f"{where}: each step names exactly one skill or action")
    validate_requirements(step.requires, where=f"{where}, step {step.skill or step.action}")
    if step.action:
        if step.action not in ACTIONS:
            raise ConfigError(f"{where}: unknown action {step.action!r}; expected one of {', '.join(ACTIONS)}")
        if step.reads or step.writes:
            raise ConfigError(f"{where}: an action takes its facts from `with`, not reads or writes")
        if step.models or step.thinking or step.options:
            raise ConfigError(f"{where}: action {step.action!r} runs no worker, so it takes no models, thinking or options")
        from swarm.actions import REGISTRY

        REGISTRY[step.action].validate(config, f"{where}, action {step.action}", step.with_)
        return
    if not step.writes:
        raise ConfigError(f"{where}: skill {step.skill!r} must write at least one fact")
    for name in step.models:
        if name not in config.models:
            raise ConfigError(f"{where}: skill {step.skill!r} names model {name!r}, which is not a declared model")
    for name in step.writes:
        _check_fact(config, name, f"{where}: skill {step.skill!r} writes")
    for name in step.reads:
        check_readable(config, name, f"{where}: skill {step.skill!r} reads")


def check_readable(config: Config, name: str, where: str) -> None:
    """A step may read an item property, a fact, `completed:<state>`, and the same of its
    parent (`parent.x`), its ancestors (`ancestors.x`), the project's in-flight work
    (`in_flight.x`) or the children a fact created (`<fact>.x`)."""
    if name in ITEM_PROPERTIES or name in config.facts or name.startswith("completed:"):
        return
    head, _, rest = name.partition(".")
    if rest and (head in ("parent", "ancestors", "in_flight") or head in config.creating_facts()):
        check_readable(config, rest, where)
        return
    raise ConfigError(f"{where} {name!r}, which is neither an item property nor in the facts table")
