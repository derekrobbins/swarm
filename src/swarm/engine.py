"""Doing the work an item waits for, and moving it on.

Nothing here knows the names of the default states, skills or facts. A state's work is
its configured steps: skills, each run by a worker that writes the facts the step names
(see workers.py and facts.py), and Swarm's own actions (see actions.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from swarm.actions import REGISTRY, Outcome
from swarm.errors import ConfigError, Stall
from swarm.facts import Recording
from swarm.items import ItemContext, Lifecycle
from swarm.machine import passes
from swarm.project import ProjectContext
from swarm.workers import Workers, choose_models
from swarm.working_copies import WorkingCopies

if TYPE_CHECKING:
    from swarm.app import Swarm


class Transition:
    """One pick-up of one item: run its state's steps, then route it."""

    def __init__(self, swarm: Swarm, project: ProjectContext, item_id: int, token: str, lease: str | None = None):
        self.db = swarm.db
        self.project = project
        self.item = ItemContext(swarm.db, project, item_id)
        self.items = Lifecycle(swarm.db, project)
        self.working_copies = WorkingCopies(self.item, swarm.paths.working_copies_dir)
        self.token = token
        row = self.item.row
        self.state = row["state"]
        self.wakes = row["wakes"]  # a wake after this point outlasts any rest this transition decides on
        self.workers = Workers(swarm, self.item, self.items, self.state, lease)

    def run(self) -> None:
        try:
            self._run()
        except Stall as e:
            self.items.stall(self.item.id, str(e))
        except Exception as e:  # a bug or a module raising outside a worker: never strand the item
            self.items.stall(self.item.id, f"{type(e).__name__}: {e}")
        finally:
            self.workers.release()
            self.db.release(self.item.id, self.token)

    def _run(self) -> None:
        for step in self.project.state(self.state).work():
            if step.requires and not passes(step.requires, self.item.view(), self.project.checks):
                continue
            if step.skill:
                self.workers.run(step)
                continue
            assert step.action is not None
            if REGISTRY[step.action].run(self, step.with_) is Outcome.REST:
                self.items.rest(self.item.id, self.project.config.limits.poll_interval, since=self.wakes)
                return
        self.db.set_fact(self.item.id, f"completed:{self.state}", True)
        self.items.route(self.item, self.state, f"after {self.state}")

    def recording(self, run_id: int | None = None, working_copy: Path | None = None) -> Recording:
        """Where an action records values on this item."""
        return Recording(self.item, self.items, run_id, working_copy)


def required_module_types(project: ProjectContext) -> dict[str, str]:
    """The module types the project's state machine cannot run without, each with what needs it first."""
    from swarm.actions import REGISTRY
    from swarm.modules.contracts import HARNESS, SEARCH_WEB, VERSION_CONTROL, WEB_SEARCH

    needed: dict[str, str] = {VERSION_CONTROL: "every state machine"}
    for name, s in project.config.states.items():
        for step in s.work():
            if step.skill:
                needed.setdefault(HARNESS, f"state {name!r}, which runs skill {step.skill!r}")
                skill = project.skills.get(step.skill)
                if skill is not None and SEARCH_WEB in skill.tools:
                    needed.setdefault(WEB_SEARCH, f"skill {step.skill!r}, which uses {SEARCH_WEB}")
            elif step.action in REGISTRY:
                for t in REGISTRY[step.action].needs:
                    needed.setdefault(t, f"action {step.action!r} in state {name!r}")
    return needed


def validate_project(project: ProjectContext) -> None:
    """Check that a project's skills and modules fit its configuration, before running."""
    from swarm.machine import validate_requirements
    from swarm.skills import validate_tools

    for module_type, what in required_module_types(project).items():
        if not project.modules.has(module_type):
            raise ConfigError(f"module type {module_type} is required by {what} but no module is configured for it")
    validate_tools(project.skills, set(project.modules.tools()))
    for name, s in project.config.states.items():
        validate_requirements(s.requires, where=f"state {name!r}", module_checks=project.checks)
        for step in s.work():
            validate_requirements(step.requires, where=f"state {name!r}", module_checks=project.checks)
            if step.skill and step.skill not in project.skills:
                raise ConfigError(f"state {name!r} uses skill {step.skill!r}, which does not exist")
            if step.skill:
                if not choose_models(project.config, step, project.skills[step.skill]):
                    raise ConfigError(
                        f"state {name!r} runs skill {step.skill!r}, but no model is declared: add one under models:")
                _check_options(project, name, step.options)


def _check_options(project: ProjectContext, state: str, options: dict[str, Any]) -> None:
    """Refuse a step's options its harness does not declare, or cannot honour."""
    from swarm.errors import ModuleError
    from swarm.modules.contracts import HARNESS, ChecksOptions
    from swarm.modules.loader import validate_options

    md = project.modules.module_dir(HARNESS)
    try:
        validate_options(md, f"state {state!r}", options)
    except ModuleError as e:
        raise ConfigError(str(e)) from e
    harness = project.modules.get(HARNESS)
    if options and hasattr(harness, "check_options"):
        checker = cast(ChecksOptions, harness)
        try:
            problems = checker.check_options(options)
        except Exception as e:  # a module's check may read files; its failure is a refusal, not a crash
            raise ConfigError(f"state {state!r}: module {md.name!r} failed checking options: {e}") from e
        if problems:
            raise ConfigError("; ".join(f"state {state!r}: {p}" for p in problems))
