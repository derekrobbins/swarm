"""Everything one project's work needs: its configuration, modules and skills."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from swarm.config import Config, StateDef
from swarm.environment import worker_environment
from swarm.errors import ConfigError, Stall
from swarm.machine import ModuleCheck
from swarm.modules.contracts import (
    HARNESS, SANDBOX, VERSION_CONTROL, ChecksStart, ExplainsHidden, Sandbox, VersionControl,
)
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

    def check_harness_starts(self, time_limit: float = 60) -> None:
        """Refuse to start when the Harness module's start command fails the way a worker
        would run it: behind the Sandbox, with the workers' environment. The refusal names
        what is missing or hidden, so the operator need not wait for an item to stall."""
        harness = self.modules.get(HARNESS) if self.modules.has(HARNESS) else None
        if not hasattr(harness, "start_command"):
            return
        command = list(cast(ChecksStart, harness).start_command())
        if not command:
            return
        env = worker_environment(self.config.worker_environment)
        directory = self.modules.directory(HARNESS)
        with tempfile.TemporaryDirectory(prefix="swarm-start-") as place:
            prefix = self.sandbox_prefix(Path(place), [], [str(directory)] if directory else [])
            try:
                done = subprocess.run([*prefix, *command], cwd=place, env=env, capture_output=True,
                                      text=True, errors="replace", timeout=time_limit)
            except FileNotFoundError:
                said = f"{command[0]}: not found"
            except subprocess.TimeoutExpired:
                said = f"no answer in {time_limit:g}s"
            else:
                if done.returncode == 0:
                    return
                lines = [ln for ln in (done.stderr + done.stdout).splitlines() if ln.strip()]
                said = lines[-1].strip() if lines else f"exit code {done.returncode}"
        reasons = self._why_not_started(command[0], env.get("PATH", ""))
        raise ConfigError(f"the harness does not start the way a worker's will: `{shlex.join(command)}` "
                          f"failed: {said}" + "".join(f"; {r}" for r in reasons))

    def _why_not_started(self, program: str, path: str) -> list[str]:
        """What keeps a program from starting in a worker: missing from the PATH, or hidden by
        the Sandbox; and the same of the interpreter its #! line names."""
        sandbox = self.modules.get(SANDBOX) if self.modules.has(SANDBOX) else None
        reasons: list[str] = []
        for name in _with_interpreter(program, path):
            found = shutil.which(name, path=path)
            if found is None:
                reasons.append(f"{name} does not exist" if os.path.isabs(name)
                               else f"{name} is not on the PATH swarm run was started with")
            elif hasattr(sandbox, "hidden"):
                why = cast(ExplainsHidden, sandbox).hidden(os.path.realpath(found))
                if why:
                    reasons.append(why)
        return reasons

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


def _with_interpreter(program: str, path: str) -> list[str]:
    """The program, then the interpreter its #! line names, such as node in `#!/usr/bin/env node`."""
    found = shutil.which(program, path=path)
    if found is None:
        return [program]
    try:
        with open(found, "rb") as f:
            first = f.readline(512).decode("utf-8", "replace")
    except OSError:
        return [program]
    if not first.startswith("#!"):
        return [program]
    words = first[2:].split()
    if words and Path(words[0]).name == "env":
        words = [w for w in words[1:] if not w.startswith("-")]
    return [program, *words[:1]]
