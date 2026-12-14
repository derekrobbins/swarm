"""Swarm's commands: what the operator can do, and the views they see."""

from __future__ import annotations

import re
import threading
from functools import cached_property
from pathlib import Path
from typing import Any

from swarm.bridge import ToolBridge
from swarm.config import PROJECT_CONFIG_NAME, load_config, project_config_dir, raw_central
from swarm.db import Db
from swarm.engine import Env, route_item, validate_env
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

    def env(self, project_id: int) -> Env:
        project = self.db.project(project_id)
        assert project is not None
        folder = Path(project["folder"])
        config = load_config(self.paths.config_file, folder)
        modules = ProjectModules(self.library, config)
        skills = load_skills([builtin_skills_dir(), self.paths.skills_dir, project_config_dir(folder) / "skills"])
        return Env(
            project=project, repo=self.db.repository(project_id), folder=folder, config=config,
            modules=modules, skills=skills, checks=modules.checks(),
        )

    def checked_env(self, project_id: int) -> Env:
        env = self.env(project_id)
        env.modules.load_all()
        validate_env(env)
        return env

    def item_row(self, item_id: int) -> Any:
        item = self.db.item(item_id)
        if item is None:
            raise SwarmError(f"no item {item_id}")
        return item

    def mirror(self, env: Env, item_id: int) -> None:
        """Mirror an item outward. Mirroring is a convenience: a failure never affects the item."""
        item = self.db.item(item_id)
        if item is None:
            return
        data = {
            "id": item["id"], "project": env.project["name"], "title": item["title"] or item["request"].splitlines()[0][:80],
            "request": item["request"], "kind": item["kind"], "impact": item["impact_override"] or item["impact"],
            "state": item["state"], "stalled": bool(item["stalled"]), "stalled_reason": item["stalled_reason"],
            "parent_id": item["parent_id"],
            "finished": item["state"] in env.config.states and env.state(item["state"]).is_terminal,
        }
        for module_type in (ISSUE_TRACKING, PROJECT_MANAGEMENT):
            if not env.modules.has(module_type):
                continue
            try:
                module = env.modules.get(module_type)
                ext = self.db.mirror_id(item_id, module_type)
                if module_type == ISSUE_TRACKING:
                    out = module.mirror_issue(env.repo_path, data, ext)
                else:
                    out = module.mirror_card(env.repo_path, data, list(env.config.states), ext)
                self.db.set_mirror_id(item_id, module_type, str(out["external_id"]))
            except Exception as e:
                self.db.add_event(item_id, "mirror_failed", f"{module_type}: {type(e).__name__}: {e}")

    def _mirror_quietly(self, project_id: int, item_id: int) -> None:
        try:
            env = self.env(project_id)
        except Exception:
            return
        self.mirror(env, item_id)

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

    def _command_item(self, command: str, project: str, text: str) -> int:
        if not text.strip():
            raise SwarmError("say what the item is")
        row = self.project_row(project)
        config = load_config(self.paths.config_file, Path(row["folder"]))
        c = config.commands.get(command)
        if c is None:
            raise SwarmError(f"no entry state is configured for the {command!r} command")
        item_id = self.db.add_item(row["id"], text.strip(), c.state, kind=c.kind)
        self._mirror_quietly(row["id"], item_id)
        return item_id

    def propose(self, project: str, text: str) -> int:
        return self._command_item("propose", project, text)

    def research(self, project: str, question: str) -> int:
        return self._command_item("research", project, question)

    def answer(self, question_id: int, option: int | None = None, text: str | None = None) -> dict[str, Any]:
        q = self.db.question(question_id)
        if q is None:
            raise SwarmError(f"no question {question_id}")
        if q["status"] != "open":
            raise SwarmError(f"question {question_id} is already settled")
        if (option is None) == (text is None or not text.strip()):
            raise SwarmError("answer with an option number or your own text, not both")
        if option is not None:
            if not 1 <= option <= len(q["options"]):
                raise SwarmError(f"choose an option from 1 to {len(q['options'])}")
            self.db.settle_question(question_id, q["options"][option - 1], option - 1, "operator")
        else:
            assert text is not None
            self.db.settle_question(question_id, text.strip(), None, "operator")
        item = self.item_row(q["item_id"])
        self.db.add_event(item["id"], "answered", f"question {question_id}")
        moved = None
        env = self.env(item["project_id"])
        work = env.state(item["state"]).work()
        waiting_on_operator = any(s.action == "operator" for s in work)
        if waiting_on_operator and not self.db.questions(item["id"], "open") and not item["claim"]:
            moved = route_item(self, env, item["id"], item["state"], "the operator answered")
            self.mirror(env, item["id"])
        return {"item_id": item["id"], "moved_to": moved}

    def retry(self, item_id: int) -> None:
        item = self.item_row(item_id)
        if not item["stalled"]:
            raise SwarmError(f"item {item_id} is not stalled")
        self.db.set_item(item_id, stalled=0, stalled_reason=None, rest_until=0, visit_epoch=self.db.last_transition_id(item_id))
        self.db.add_event(item_id, "retry", "cleared by the operator")
        self._mirror_quietly(item["project_id"], item_id)

    def reject(self, item_id: int) -> list[int]:
        item = self.item_row(item_id)
        env = self.env(item["project_id"])
        rejected_state = env.config.rejected_state
        done_state = env.config.done_state
        affected = []
        stack = [item_id]
        while stack:
            iid = stack.pop()
            row = self.item_row(iid)
            stack.extend(c["id"] for c in self.db.children(iid))
            if row["state"] in (done_state, rejected_state):
                continue
            self.db.set_fact(iid, "rejected", True)
            self.db.move(iid, row["state"], rejected_state, "rejected by the operator")
            self.db.set_item(iid, stalled=0, stalled_reason=None)
            affected.append(iid)
            self.mirror(env, iid)
        return affected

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
            items = []
            try:
                operator_states = {
                    n for n, s in load_config(self.paths.config_file, Path(p["folder"])).states.items()
                    if any(st.action == "operator" for st in s.work())
                }
            except SwarmError:
                operator_states = set()
            for i in self.db.items(p["id"]):
                waiting = []
                if i["state"] in operator_states:
                    for q in self.db.questions(i["id"], "open"):
                        waiting.append({
                            "id": q["id"], "question": q["text"], "options": q["options"],
                            "recommended": q["recommended"] + 1, "tradeoffs": q["tradeoffs"],
                            "consequential": q["consequential"],
                            "dissent": [a for a in q["blind_answers"] if a["option"] != q["recommended"]],
                        })
                items.append({
                    "id": i["id"], "title": i["title"] or i["request"].splitlines()[0][:80], "kind": i["kind"],
                    "impact": i["impact_override"] or i["impact"], "state": i["state"], "parent_id": i["parent_id"],
                    "claimed": i["claim"] is not None, "stalled": bool(i["stalled"]),
                    "stalled_reason": i["stalled_reason"], "questions": waiting,
                })
            out.append({"project": p["name"], "folder": p["folder"], "items": items})
        return out

    def history(self, item_id: int) -> dict[str, Any]:
        item = self.item_row(item_id)
        return {
            "item": {"id": item["id"], "title": item["title"], "request": item["request"], "state": item["state"]},
            "facts": self.db.facts(item_id),
            "findings": [dict(f) for f in self.db.findings(item_id, kept_only=False)],
            "questions": self.db.questions(item_id),
            "children": [c["id"] for c in self.db.children(item_id)],
            "blockers": [b["id"] for b in self.db.blockers(item_id)],
            "events": self.db.history(item_id),
        }

    def run(self, until_idle: bool = False) -> None:
        from swarm.orchestrator import Orchestrator

        Orchestrator(self).run(until_idle=until_idle)
