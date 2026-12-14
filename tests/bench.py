"""A project assembled in memory, for testing core modules through their own interfaces:
a temporary Swarm db, a small state machine, and stand-in Swarm modules handed in directly
rather than chosen through the central configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from driver import DEFAULT_SET, included_configuration, included_machine
from swarm.config import Config, deep_merge, validate_config
from swarm.db import Db
from swarm.items import Lifecycle
from swarm.project import ProjectContext
from swarm.skills import Skill

# A machine small enough to hold in the head: an item waits in `start` until `go` is set,
# then in `middle` until `finished` is.
MACHINE: dict[str, Any] = {
    "kinds": ["feature", "question"],
    "facts": {"go": {"type": "boolean"}, "finished": {"type": "boolean"}},
    "states": {
        "start": {"action": "wait", "next": ["middle"], "requires": [{"no_fact": "go"}]},
        "middle": {"action": "wait", "next": ["end"], "requires": [{"fact_true": "go"}]},
        "end": {"requires": [{"fact_true": "finished"}]},
    },
}


class StandInModules:
    """The Swarm modules a project uses, given as objects keyed by module type."""

    def __init__(self, by_type: dict[str, Any] | None = None):
        self.by_type = dict(by_type or {})

    def has(self, module_type: str) -> bool:
        return module_type in self.by_type

    def directory(self, module_type: str) -> Path | None:
        return None

    def get(self, module_type: str) -> Any:
        return self.by_type.get(module_type)

    def tools(self) -> dict[str, Any]:
        return {}

    def checks(self) -> dict[str, Any]:
        return {}


def config(overrides: dict[str, Any]) -> Config:
    """The included configuration with its state machine replaced by `overrides`."""
    raw = {**included_configuration(), **included_machine()}
    raw.pop("platforms", None)
    for key in ("states", "facts", "commands"):
        raw[key] = {}
    raw["modules"]["sandbox"] = None
    cfg = Config.model_validate(deep_merge(raw, overrides))
    validate_config(cfg)
    return cfg


class Bench:
    def __init__(self, tmp_path: Path, machine: dict[str, Any] | None = None, modules: dict[str, Any] | None = None,
                 skills: dict[str, Skill] | None = None):
        self.tmp = tmp_path
        self.db = Db(tmp_path / "swarm.db")
        folder = tmp_path / "project"
        folder.mkdir()
        self.project_id = self.db.add_project("app", str(folder), str(folder), "main")
        self.modules = StandInModules(modules)
        self.project = ProjectContext(
            row=self.db.project(self.project_id), repository=self.db.repository(self.project_id), folder=folder,
            config=config(machine or MACHINE), modules=self.modules,  # type: ignore[arg-type]
            skills=skills or {}, checks={},
        )
        self.items = Lifecycle(self.db, self.project)

    def create(self, request: str = "an item", state: str = "start", **kwargs: Any) -> int:
        return self.items.create(self.project_id, request, state, **kwargs)

    def row(self, item_id: int) -> Any:
        row = self.db.item(item_id)
        assert row is not None
        return row

    def resting(self, item_id: int) -> bool:
        return self.row(item_id)["rest_until"] > 0

    def rest(self, item_id: int) -> None:
        self.items.rest(item_id, 60, since=self.row(item_id)["wakes"])


def git_module() -> Any:
    """The built-in Git module, for tests that need real working copies."""
    from swarm.modules.loader import load_module

    return load_module(DEFAULT_SET / "modules" / "git")
