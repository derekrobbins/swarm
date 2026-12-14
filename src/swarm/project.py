"""Everything one project's work needs: its configuration, modules and skills."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swarm.config import Config, StateDef
from swarm.errors import ConfigError, Stall
from swarm.machine import ModuleCheck
from swarm.modules.contracts import SANDBOX, VERSION_CONTROL, Sandbox, VersionControl
from swarm.modules.registry import ProjectModules
from swarm.skills import Skill

PROTECTED_DIR = ".swarm"


@dataclass
class ProjectContext:
    """Read fresh for each piece of work, so configuration changes apply at once."""

    row: Any  # the project's row in the db
    repository: Any
    folder: Path
    config: Config
    modules: ProjectModules
    skills: dict[str, Skill]
    checks: dict[str, ModuleCheck]

    @property
    def repository_path(self) -> str:
        return self.repository["location"]

    @property
    def main_branch(self) -> str:
        return self.repository["main_branch"]

    @property
    def vc(self) -> VersionControl:
        """The Version Control module."""
        return self.modules.get(VERSION_CONTROL)

    def state(self, name: str) -> StateDef:
        return self.config.states[name]

    def skill(self, name: str) -> Skill:
        if name not in self.skills:
            raise Stall(f"no skill named {name!r}")
        return self.skills[name]

    def sandbox(self) -> Sandbox | None:
        """The configured Sandbox module, or None if none is configured. Raises if it is configured
        but cannot run here: harness workers never fall back to running unconfined."""
        sandbox = self.modules.get(SANDBOX)
        if sandbox is not None and not sandbox.available():
            choice = self.config.modules.get(SANDBOX)
            name = choice.module if choice else SANDBOX
            raise ConfigError(f"the Sandbox module {name!r} is not available here; install what it needs, or set "
                              "`sandbox: null` under `modules:` where the sandbox is chosen: under `platforms:` in the "
                              "central configuration when it is chosen there, or in the project's .swarm/config.yaml, "
                              "to run harness workers unconfined")
        return sandbox

    def sandbox_prefix(self, working_copy: Path, writable: list[str], readable: list[str]) -> list[str]:
        """The command prefix that confines a worker process, or [] without a Sandbox. The
        worker may write `writable` and must be able to read `readable`, wherever it is."""
        try:
            sandbox = self.sandbox()
        except ConfigError as e:
            raise Stall(str(e)) from e
        if sandbox is None:
            return []
        # The project's own repository is read-only: a worker that could write its hooks or
        # refs would act through Swarm's own version control commands.
        read_only = list(dict.fromkeys([
            str(working_copy / PROTECTED_DIR), self.repository_path, str(self.folder / PROTECTED_DIR), *readable,
        ]))
        return list(sandbox.command_prefix(str(working_copy), writable, read_only))
