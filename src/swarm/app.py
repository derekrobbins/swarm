"""Swarm's commands: what the operator can do, and the views they see."""

from __future__ import annotations

import re
import threading
from functools import cached_property
from pathlib import Path
from typing import Any

from swarm.bridge import ToolBridge
from swarm.config import (
    PROJECT_CONFIG_NAME, CommandDef, CreateEffect, MoveEffect, SetEffect, load_config, project_config_dir, raw_central,
)
from swarm.db import Db
from swarm.engine import validate_project
from swarm.items import effective_impact, item_label
from swarm.project import ProjectContext
from swarm.errors import SwarmError
from swarm.modules.contracts import CODE_HOSTING, ISSUE_TRACKING, PROJECT_MANAGEMENT, VERSION_CONTROL
from swarm.modules.registry import ModuleLibrary, ProjectModules
from swarm.paths import Paths, default_paths
from swarm.servers import ServerPool
from swarm.skills import builtin_skills_dir, load_skills

PROJECT_CONFIG_TEMPLATE = """\
# Project configuration for Swarm. Keys here override the central configuration key by
# key; the state machine merges per state and lists are replaced whole. Only the
# operator edits this directory: workers can neither change it nor have changes to it
# accepted.
#
# verification: the command that proves a change works, run by Swarm in the working copy.
# verification: uv run pytest
"""

AGENTS_TEMPLATE = """\
# Agent instructions

Read these before working on this project:

- `GLOSSARY.md`: the project's vocabulary. Use its terms and avoid the synonyms it lists.
- `docs/adr/`: decision records. Do not contradict one; if your work must, say so.

Workers only edit files in their working copy. Swarm commits, merges and publishes.
"""


class Swarm:
    def __init__(self, paths: Paths | None = None):
        self.paths = paths or default_paths()
        self.paths.ensure()
        self.db = Db(self.paths.db_file)
        self._lock = threading.Lock()

    def close(self) -> None:
        if "bridge" in self.__dict__:
            self.bridge.close()
        self.db.close()

    # Shared machinery

    @cached_property
    def central(self) -> dict[str, Any]:
        return raw_central(self.paths.config_file)

    @cached_property
    def library(self) -> ModuleLibrary:
        return ModuleLibrary(self.central.get("module_sources") or [])

    @cached_property
    def pool(self) -> ServerPool:
        return ServerPool(load_config(self.paths.config_file).model_servers)

    @cached_property
    def bridge(self) -> ToolBridge:
        return ToolBridge()

    def project_row(self, name: str) -> Any:
        row = self.db.project(name)
        if row is None:
            raise SwarmError(f"no project named {name!r}")
        return row

    def project(self, project_id: int) -> ProjectContext:
        row = self.db.project(project_id)
        assert row is not None
        folder = Path(row["folder"])
        config = load_config(self.paths.config_file, folder)
        modules = ProjectModules(self.library, config)
        skills = load_skills([builtin_skills_dir(), self.paths.skills_dir, project_config_dir(folder) / "skills"])
        return ProjectContext(
            row=row, repository=self.db.repository(project_id), folder=folder, config=config,
            modules=modules, skills=skills, checks=modules.checks(),
        )

    def checked_project(self, project_id: int) -> ProjectContext:
        project = self.project(project_id)
        project.modules.load_all()
        validate_project(project)
        return project

    def item_row(self, item_id: int) -> Any:
        item = self.db.item(item_id)
        if item is None:
            raise SwarmError(f"no item {item_id}")
        return item

    def mirror(self, project: ProjectContext, item_id: int) -> None:
        """Mirror an item outward. Mirroring is a convenience: a failure never affects the item."""
        item = self.db.item(item_id)
        if item is None:
            return
        data = {
            "id": item["id"], "project": project.row["name"], "title": item_label(item),
            "request": item["request"], "kind": item["kind"], "impact": effective_impact(item),
            "state": item["state"], "stalled": bool(item["stalled"]), "stalled_reason": item["stalled_reason"],
            "parent_id": item["parent_id"],
            "finished": item["state"] in project.config.states and project.state(item["state"]).is_terminal,
        }
        for module_type in (ISSUE_TRACKING, PROJECT_MANAGEMENT):
            if not project.modules.has(module_type):
                continue
            try:
                module = project.modules.get(module_type)
                ext = self.db.mirror_id(item_id, module_type)
                if module_type == ISSUE_TRACKING:
                    out = module.mirror_issue(project.repository_path, data, ext)
                else:
                    out = module.mirror_card(project.repository_path, data, list(project.config.states), ext)
                self.db.set_mirror_id(item_id, module_type, str(out["external_id"]))
            except Exception as e:
                self.db.add_event(item_id, "mirror_failed", f"{module_type}: {type(e).__name__}: {e}")

    def _mirror_quietly(self, project_id: int, item_id: int) -> None:
        try:
            project = self.project(project_id)
        except Exception:
            return
        self.mirror(project, item_id)

    # Commands

    def new_project(self, name: str) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise SwarmError("a project name may use letters, digits, '.', '_' and '-'")
        if self.db.project(name) is not None:
            raise SwarmError(f"a project named {name!r} is already registered")
        config = load_config(self.paths.config_file)
        folder = Path(config.projects_dir).expanduser() / name
        if folder.exists() and any(folder.iterdir()):
            raise SwarmError(f"{folder} already exists and is not empty")
        conf_dir = project_config_dir(folder)
        conf_dir.mkdir(parents=True, exist_ok=True)
        (conf_dir / PROJECT_CONFIG_NAME).write_text(PROJECT_CONFIG_TEMPLATE, encoding="utf-8")
        (folder / "AGENTS.md").write_text(AGENTS_TEMPLATE, encoding="utf-8")
        modules = ProjectModules(self.library, config)
        vc = modules.get(VERSION_CONTROL)
        main = vc.create_repository(str(folder))["main_branch"]
        pid = self.db.add_project(name, str(folder), str(folder), main)
        published = None
        if modules.has(CODE_HOSTING):
            published = modules.get(CODE_HOSTING).publish(str(folder), name)
        return {"id": pid, "name": name, "folder": str(folder), "main_branch": main, "published": published}

    # Commands the configuration defines

    def command(self, name: str, target: str, text: str | None = None, option: int | None = None) -> dict[str, Any]:
        """Run a command the project's configuration defines: `create` takes a project and
        text; `set` and `move` take an item."""
        if self.db.project(target) is not None or not target.lstrip("#").isdigit():
            row = self.project_row(target)
            config = load_config(self.paths.config_file, Path(row["folder"]))
            c = _configured(config.commands, name, row["name"])
            if not isinstance(c.effect, CreateEffect):
                raise SwarmError(f"the {name!r} command acts on an item; name an item number")
            return {"created": self._create(c.effect, row, text)}
        item = self.item_row(int(target.lstrip("#")))
        project = self.project(item["project_id"])
        effect = _configured(project.config.commands, name, project.row["name"]).effect
        if isinstance(effect, SetEffect):
            self._set(name, effect, project, item, text, option)
            return {"set": effect.fact, "item": item["id"]}
        if isinstance(effect, MoveEffect):
            return {"moved": self._move(name, effect, project, item), "state": effect.state}
        raise SwarmError(f"the {name!r} command creates items in a project; name a project, not an item")

    def _create(self, effect: CreateEffect, row: Any, text: str | None) -> int:
        if not text or not text.strip():
            raise SwarmError("say what the item is")
        item_id = self.db.add_item(row["id"], text.strip(), effect.state, kind=effect.kind)
        self._mirror_quietly(row["id"], item_id)
        return item_id

    def _set(self, name: str, effect: SetEffect, project: ProjectContext, item: Any, text: str | None, option: int | None) -> None:
        if item["state"] not in effect.states:
            raise SwarmError(f"item {item['id']} is in {item['state']!r}, not waiting for {name!r}")
        value: Any
        if project.config.facts[effect.fact].type == "boolean":
            word = (text or "").strip().lower()
            if option is not None or word not in ("yes", "no"):
                raise SwarmError("answer yes or no")
            value = word == "yes"
        elif (option is None) == (text is None or not text.strip()):
            raise SwarmError("give one of an option number or your own text")
        elif option is not None:
            choices = self.db.facts(item["id"]).get(effect.choices) if effect.choices else None
            if not choices:
                raise SwarmError(f"item {item['id']} has no options to choose from; give your own text")
            if not 1 <= option <= len(choices):
                raise SwarmError(f"choose an option from 1 to {len(choices)}")
            value = choices[option - 1]
        else:
            assert text is not None
            value = text.strip()
        self.db.set_fact(item["id"], effect.fact, value)
        self.db.add_event(item["id"], name, f"{effect.fact} set by the operator")
        self.db.set_item(item["id"], rest_until=0)
        self.mirror(project, item["id"])

    def _move(self, name: str, effect: MoveEffect, project: ProjectContext, item: Any) -> list[int]:
        states = project.config.states
        affected = []
        stack = [item["id"]]
        while stack:
            row = self.item_row(stack.pop())
            if effect.descendants:
                stack.extend(c["id"] for c in self.db.children(row["id"]))
            if row["state"] not in states or states[row["state"]].is_terminal:
                continue
            for fact, value in effect.facts.items():
                self.db.set_fact(row["id"], fact, value)
            self.db.move(row["id"], row["state"], effect.state, f"{name} by the operator")
            self.db.set_item(row["id"], stalled=0, stalled_reason=None)
            for waiting in self.db.dependents(row["id"]):  # items waiting on this one look again
                self.db.set_item(waiting, rest_until=0)
            affected.append(row["id"])
            self.mirror(project, row["id"])
        return affected

    # Commands on Swarm itself

    def retry(self, item_id: int) -> None:
        item = self.item_row(item_id)
        if not item["stalled"]:
            raise SwarmError(f"item {item_id} is not stalled")
        self.db.set_item(item_id, stalled=0, stalled_reason=None, rest_until=0, visit_epoch=self.db.last_transition_id(item_id))
        self.db.add_event(item_id, "retry", "cleared by the operator")
        self._mirror_quietly(item["project_id"], item_id)

    def set_impact(self, item_id: int, impact: int) -> None:
        if not 1 <= impact <= 5:
            raise SwarmError("impact is from 1 to 5")
        item = self.item_row(item_id)
        self.db.set_item(item_id, impact_override=impact)
        self.db.add_event(item_id, "impact", f"set to {impact} by the operator")
        self._mirror_quietly(item["project_id"], item_id)

    # Views

    def status(self, project: str | None = None) -> list[dict[str, Any]]:
        projects = [self.project_row(project)] if project else self.db.projects()
        out = []
        for p in projects:
            try:
                config = load_config(self.paths.config_file, Path(p["folder"]))
                commands, facts_table = config.commands, config.facts
            except SwarmError:
                commands, facts_table = {}, {}
            waiting_on = {st: (n, c.set) for n, c in commands.items() if c.set for st in c.set.states}
            items = []
            for i in self.db.items(p["id"]):
                entry = {
                    "id": i["id"], "title": item_label(i), "request": i["request"], "kind": i["kind"],
                    "impact": effective_impact(i), "state": i["state"], "parent_id": i["parent_id"],
                    "claimed": i["claim"] is not None, "stalled": bool(i["stalled"]),
                    "stalled_reason": i["stalled_reason"], "awaiting": None,
                }
                if i["state"] in waiting_on:
                    name, effect = waiting_on[i["state"]]
                    facts = self.db.facts(i["id"])
                    entry["awaiting"] = {
                        "command": name,
                        "yes_no": effect.fact in facts_table and facts_table[effect.fact].type == "boolean",
                        "choices": facts.get(effect.choices) if effect.choices else None,
                        "shows": {f: facts[f] for f in effect.shows if f in facts},
                    }
                items.append(entry)
            out.append({"project": p["name"], "folder": p["folder"], "items": items})
        return out

    def history(self, item_id: int) -> dict[str, Any]:
        item = self.item_row(item_id)
        return {
            "item": {"id": item["id"], "title": item["title"], "request": item["request"], "state": item["state"]},
            "facts": self.db.facts(item_id),
            "findings": [dict(f) for f in self.db.findings(item_id, kept_only=False)],
            "children": [c["id"] for c in self.db.children(item_id)],
            "blockers": [b["id"] for b in self.db.blockers(item_id)],
            "events": self.db.history(item_id),
        }

    def run(self, until_idle: bool = False) -> None:
        from swarm.orchestrator import Orchestrator

        Orchestrator(self).run(until_idle=until_idle)


def _configured(commands: dict[str, CommandDef], name: str, project: str) -> CommandDef:
    if name not in commands:
        known = ", ".join(sorted(commands)) or "none"
        raise SwarmError(f"project {project!r} configures no {name!r} command; its commands: {known}")
    return commands[name]
