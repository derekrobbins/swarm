"""Swarm's commands: what the operator can do, and the views they see."""

from __future__ import annotations

import os
import re
import shutil
import threading
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from swarm.bridge import ToolBridge
from swarm.config import (
    PROJECT_CONFIG_NAME, CommandDef, CreateEffect, MoveEffect, SetEffect, load_config, project_config_dir, raw_central,
    source_dirs,
)
from swarm.db import Db
from swarm.engine import validate_project
from swarm.facts import fact_type
from swarm.items import Lifecycle, effective_impact, item_label, item_ref
from swarm.project import ProjectContext
from swarm.errors import SwarmError
from swarm.modules.contracts import CODE_HOSTING, VERSION_CONTROL, VersionControl
from swarm.modules.registry import ModuleLibrary, ProjectModules
from swarm.paths import Paths, default_paths
from swarm.servers import ServerPool
from swarm.skills import load_skills
from swarm.working_copies import remove_working_copies_under, repository_working_copies

if TYPE_CHECKING:
    from swarm.web import WebServer

PROJECT_CONFIG_TEMPLATE = """\
# Project configuration for Swarm. Keys here override the central configuration key by
# key; mappings merge and lists are replaced whole. Changes to the state machine go in
# machine.yaml beside this file, which merges over the central state machine state by
# state. Only the operator edits this directory: workers can neither change it nor have
# changes to it accepted.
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
        self._pool: ServerPool | None = None
        self._bridge: ToolBridge | None = None

    def close(self) -> None:
        if self._bridge is not None:
            self._bridge.close()
        self.db.close()

    # Shared machinery

    @cached_property
    def central(self) -> dict[str, Any]:
        return raw_central(self.paths.config_file)

    @cached_property
    def library(self) -> ModuleLibrary:
        config_dir = self.paths.config_dir
        return ModuleLibrary(source_dirs(self.central.get("module_sources") or [], config_dir=config_dir), config_dir)

    @property
    def pool(self) -> ServerPool:
        with self._lock:
            if self._pool is None:
                self._pool = ServerPool(load_config(self.paths.config_file).model_servers)
            return self._pool

    @property
    def bridge(self) -> ToolBridge:
        """Started when the first worker needs a bridged tool."""
        with self._lock:
            if self._bridge is None:
                self._bridge = ToolBridge()
            return self._bridge

    def project_row(self, name: str) -> Any:
        row = self.db.project(name)
        if row is None:
            raise SwarmError(f"no project named {name!r}")
        return row

    def project(self, project_id: int) -> ProjectContext:
        """The project and its configuration; SwarmError if it has been removed, or if its
        configuration cannot be read."""
        row = self.db.project(project_id)
        if row is None:
            raise SwarmError(f"no project with id {project_id}")
        folder = Path(row["folder"])
        config = load_config(self.paths.config_file, folder)
        modules = ProjectModules(self.library, config)
        skills = load_skills(source_dirs(config.skill_sources, config_dir=self.paths.config_dir, project=folder))
        return ProjectContext(
            row=row, repository=self.db.repository(project_id), folder=folder, config=config,
            modules=modules, skills=skills, checks=modules.checks(),
        )

    def checked_project(self, project_id: int) -> ProjectContext:
        project = self.project(project_id)
        project.modules.load_all()
        validate_project(project)
        return project

    def _row(self, item_id: int) -> Any:
        item = self.db.item(item_id)
        assert item is not None
        return item

    def item_row(self, ref: str, cwd: Path | None = None) -> Any:
        """The item `ref` names: `<project>#<number>`, or `<number>` or `#<number>` for an item
        of the project whose folder `cwd` (by default the current directory) is in."""
        name, _, number = ref.rpartition("#")
        if not re.fullmatch(r"[0-9]{1,18}", number) or int(number) < 1:  # 18 digits fit in SQLite's integer
            raise SwarmError(f"{ref!r} is not an item; name it as <project>#<number>")
        project = self.project_row(name) if name else self._project_at(cwd or Path.cwd())
        if project is None:
            raise SwarmError(f"name the item as <project>#<number>; {ref!r} only names an item inside a project's folder")
        item = self.db.item_by_number(project["id"], int(number))
        if item is None:
            raise SwarmError(f"no item {item_ref(project['name'], int(number))}")
        return item

    def _project_at(self, cwd: Path) -> Any:
        """The registered project whose folder is cwd or holds it, the innermost if several do."""
        here = cwd.resolve()
        found = [p for p in self.db.projects() if (folder := Path(p["folder"]).resolve()) == here or folder in here.parents]
        return max(found, key=lambda p: len(Path(p["folder"]).resolve().parts), default=None)

    def ref(self, item: Any) -> str:
        """How the operator names this item row."""
        return item_ref(self._row_project_name(item), item["number"])

    def _row_project_name(self, item: Any) -> str:
        project = self.db.project(item["project_id"])
        assert project is not None
        return project["name"]

    def lifecycle(self, project_id: int) -> Lifecycle:
        """The item lifecycle for a project. A configuration that cannot be read must not
        stop the operator changing items; then nothing is mirrored."""
        try:
            project: ProjectContext | None = self.project(project_id)
        except Exception:
            project = None
        return Lifecycle(self.db, project)

    # Commands

    def new_project(self, name: str) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise SwarmError("a project name may use letters, digits, '.', '_' and '-'")
        if name.isdigit():
            raise SwarmError("a project name may not be only digits")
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
        hosting = modules.get(CODE_HOSTING)
        published = hosting.publish(str(folder), name) if hosting else None
        return {"id": pid, "name": name, "folder": str(folder), "main_branch": main, "published": published}

    def remove_project(self, name: str, delete_folder: bool = False) -> dict[str, Any]:
        """Unregister the project and delete everything Swarm keeps for it, and its folder
        too if asked. A published repository and mirrored items are left as they are."""
        row = self.project_row(name)
        repository = self.db.repository(row["id"])
        try:
            vc: VersionControl | None = self.project(row["id"]).vc
        except Exception:
            vc = None  # its configuration cannot be read; its working copies are still deleted
        runs = self.db.remove_project(row["id"])
        working_copies = repository_working_copies(self.paths.working_copies_dir, repository["id"])
        left: list[str] = []
        if vc is not None and not delete_folder:
            try:
                left += remove_working_copies_under(vc, repository["location"], working_copies)
            except Exception as e:
                left.append(f"the working copies its repository lists ({e})")
        doomed = [working_copies, *(self.paths.run_dir(r) for r in runs)] + ([Path(row["folder"])] if delete_folder else [])
        left += [problem for d in doomed if (problem := _delete(d))]
        if left:
            raise SwarmError(f"removed project {name!r}, but could not delete: {'; '.join(left)}")
        return {"name": name, "folder": row["folder"], "folder_deleted": delete_folder}

    # Commands the configuration defines

    def command(self, name: str, target: str, text: str | None = None, option: int | None = None) -> dict[str, Any]:
        """Run a command the project's configuration defines: `create` takes a project and
        text; `set` and `move` take an item."""
        if "#" not in target and not re.fullmatch(r"[0-9]+", target):
            row = self.project_row(target)
            config = load_config(self.paths.config_file, Path(row["folder"]))
            c = _configured(config.commands, name, row["name"])
            if not isinstance(c.effect, CreateEffect):
                raise SwarmError(f"the {name!r} command acts on an item; name an item number")
            return {"created": self._create(c.effect, row, text)}
        item = self.item_row(target)
        project = self.project(item["project_id"])
        effect = _configured(project.config.commands, name, project.row["name"]).effect
        if isinstance(effect, SetEffect):
            self._set(name, effect, project, item, text, option)
            return {"set": effect.fact, "item": self.ref(item)}
        if isinstance(effect, MoveEffect):
            return {"moved": self._move(name, effect, project, item), "state": effect.state}
        raise SwarmError(f"the {name!r} command creates items in a project; name a project, not an item")

    def _create(self, effect: CreateEffect, row: Any, text: str | None) -> str:
        if not text or not text.strip():
            raise SwarmError("say what the item is")
        item_id = self.lifecycle(row["id"]).create(row["id"], text.strip(), effect.state, kind=effect.kind)
        return item_ref(row["name"], self._row(item_id)["number"])

    def _set(self, name: str, effect: SetEffect, project: ProjectContext, item: Any, text: str | None, option: int | None) -> None:
        if item["state"] not in effect.states:
            raise SwarmError(f"item {self.ref(item)} is in {item['state']!r}, not waiting for {name!r}")
        choices = self.db.facts(item["id"]).get(effect.choices) if effect.choices else None
        value = fact_type(project.config.facts[effect.fact]).answer(text, option, choices)
        self.db.set_fact(item["id"], effect.fact, value)
        self.db.add_event(item["id"], name, f"{effect.fact} set by the operator")
        Lifecycle(self.db, project).wake(item["id"])

    def _move(self, name: str, effect: MoveEffect, project: ProjectContext, item: Any) -> list[str]:
        states, items = project.config.states, Lifecycle(self.db, project)
        affected = []
        stack = [item["id"]]
        while stack:
            row = self._row(stack.pop())
            if effect.descendants:
                stack.extend(c["id"] for c in self.db.children(row["id"]))
            if row["state"] not in states or states[row["state"]].is_terminal:
                continue
            for fact, value in effect.facts.items():
                self.db.set_fact(row["id"], fact, value)
            items.move(row["id"], effect.state, f"{name} by the operator")
            affected.append(item_ref(project.row["name"], row["number"]))
        return affected

    # Commands on Swarm itself

    def retry(self, ref: str) -> str:
        item = self.item_row(ref)
        if not item["stalled"]:
            raise SwarmError(f"item {self.ref(item)} is not stalled")
        self.lifecycle(item["project_id"]).start_afresh(item["id"])
        self.db.add_event(item["id"], "retry", "cleared by the operator")
        return self.ref(item)

    def set_impact(self, ref: str, impact: int) -> str:
        if not 1 <= impact <= 5:
            raise SwarmError("impact is from 1 to 5")
        item = self.item_row(ref)
        self.lifecycle(item["project_id"]).override_impact(item["id"], impact)
        self.db.add_event(item["id"], "impact", f"set to {impact} by the operator")
        return self.ref(item)

    # Views

    def status(self, project: str | None = None) -> list[dict[str, Any]]:
        projects = [self.project_row(project)] if project else self.db.projects()
        out = []
        for p in projects:
            error: str | None = None
            try:
                config = self.project(p["id"]).config
                commands, facts_table, states = config.commands, config.facts, config.states
            except SwarmError as e:
                if self.db.project(p["id"]) is None:
                    continue  # removed since it was listed
                error = str(e)
                commands, facts_table, states = {}, {}, {}
            waiting_on = {st: (n, c.set) for n, c in commands.items() if c.set for st in c.set.states}
            marked = {n: f.mark for n, f in facts_table.items() if f.mark}

            def marks(facts: dict[str, Any], marked: dict[str, str] = marked) -> list[str]:
                return [mark for name, mark in marked.items() if facts.get(name) not in (None, "", [], {})]

            items = []
            rows = self.db.items(p["id"])
            numbers = {i["id"]: i["number"] for i in rows}
            for i in rows:
                entry = {
                    "number": i["number"], "title": item_label(i), "request": i["request"], "kind": i["kind"],
                    "impact": effective_impact(i), "state": i["state"], "parent_number": numbers.get(i["parent_id"]),
                    "claimed": i["claim"] is not None, "stalled": bool(i["stalled"]),
                    "stalled_reason": i["stalled_reason"], "awaiting": None,
                    "marks": marks(self.db.facts(i["id"])),
                    "finished": i["state"] in states and states[i["state"]].is_terminal, "attention": None,
                }
                facts = self.db.facts(i["id"])
                if i["state"] in waiting_on:
                    name, effect = waiting_on[i["state"]]
                    entry["awaiting"] = {
                        "command": name,
                        "yes_no": effect.fact in facts_table and fact_type(facts_table[effect.fact]).yes_no,
                        "choices": facts.get(effect.choices) if effect.choices else None,
                        "shows": {f: facts[f] for f in effect.shows if f in facts},
                    }
                state = states.get(i["state"])
                if i["stalled"]:
                    entry["attention"] = {"why": "stalled", "text": i["stalled_reason"], "shows": {}}
                elif entry["awaiting"]:
                    entry["attention"] = {"why": "command", "text": commands[entry["awaiting"]["command"]].help,
                                          "shows": entry["awaiting"]["shows"]}
                elif state is not None and state.attention is not None and i["rest_until"] > 0:
                    entry["attention"] = {"why": "state", "text": state.attention.text,
                                          "shows": {f: facts[f] for f in state.attention.shows if f in facts}}
                items.append(entry)
            out.append({"project": p["name"], "folder": p["folder"], "items": items, "error": error})
        return out

    def machine(self, project: str) -> dict[str, Any]:
        """A project's kinds, states and commands in the configuration's order; all empty when
        the configuration cannot be read."""
        row = self.project_row(project)
        try:
            config = self.project(row["id"]).config
        except SwarmError:
            return {"kinds": [], "states": [], "commands": []}
        return {
            "kinds": list(config.kinds),
            "states": [{"name": n, "terminal": s.is_terminal} for n, s in config.states.items()],
            "commands": [
                {"name": n, "help": c.help, "effect": "create" if c.create else "set" if c.set else "move"}
                for n, c in config.commands.items()
            ],
        }

    def history(self, ref: str) -> dict[str, Any]:
        item = self.item_row(ref)
        item_id = item["id"]
        return {
            "item": {"project": self._row_project_name(item), "number": item["number"], "title": item["title"],
                     "request": item["request"], "state": item["state"]},
            "facts": self.db.facts(item_id),
            "findings": [{k: v for k, v in dict(f).items() if k != "item_id"} for f in self.db.findings(item_id, kept_only=False)],
            "children": [c["number"] for c in self.db.children(item_id)],
            "blockers": [b["number"] for b in self.db.blockers(item_id)],
            "events": self.db.history(item_id),
        }

    def run(self, until_idle: bool = False) -> None:
        from swarm.orchestrator import Orchestrator

        server = None if until_idle else self._web_server()
        try:
            if server is not None:
                server.start()
                print(f"Web UI: {server.url}/", flush=True)
            Orchestrator(self).run(until_idle=until_idle)
        finally:
            if server is not None:
                server.close()

    def _web_server(self) -> WebServer | None:
        """The web UI the central configuration asks for, or None. Built from the validated
        configuration, so a wildcard host always has its token."""
        web = load_config(self.paths.config_file).web
        if web is None:
            return None
        from swarm.web import WebServer

        token = None
        if web.token is not None:
            token = os.environ.get(web.token["env"])
            if not token:
                raise SwarmError(f"web: token comes from the environment variable {web.token['env']}, which is not set")
        return WebServer(self, web.host, web.port, token)


def removal_notice(name: str, items: int, folder: str, delete_folder: bool) -> str:
    """What removing a project deletes, as both operator interfaces say it before they remove it."""
    return (f"This deletes project {name}, its {items} items and their history,"
            f" and will {'delete' if delete_folder else 'keep'} its folder {folder}.")


def _delete(directory: Path) -> str | None:
    """Delete the directory if it exists, or say why it could not be."""
    try:
        shutil.rmtree(directory)
    except FileNotFoundError:
        pass
    except OSError as e:
        return f"{directory} ({e.strerror or e})"
    return None


def _configured(commands: dict[str, CommandDef], name: str, project: str) -> CommandDef:
    if name not in commands:
        known = ", ".join(sorted(commands)) or "none"
        raise SwarmError(f"project {project!r} configures no {name!r} command; its commands: {known}")
    return commands[name]
