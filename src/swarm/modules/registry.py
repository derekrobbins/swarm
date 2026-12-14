"""The modules a project uses, loaded from the configuration's module sources and profiles."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Literal, overload

from swarm.config import Config
from swarm.errors import ModuleError
from swarm.machine import ModuleCheck
from swarm.modules.contracts import (
    ALL_TYPES, Harness, CodeHosting, IssueTracking, ProjectManagement, Sandbox, SuppliesChecks,
    VersionControl, WebSearch,
)
from swarm.modules.loader import ModuleDir, discover, load_module
from swarm.modules.manifest import ToolSpec


class ModuleLibrary:
    """Every available module, and one instance per (module, profile), shared by all projects."""

    def __init__(self, sources: list[Path], config_dir: Path | None = None):
        self._dirs = discover(sources)
        self._config_dir = config_dir  # where a module's path settings may start from
        self._instances: dict[tuple[str, str], Any] = {}
        self._lock = threading.Lock()

    def dir(self, name: str) -> ModuleDir:
        if name not in self._dirs:
            raise ModuleError(f"no module named {name!r}; available: {', '.join(sorted(self._dirs))}")
        return self._dirs[name]

    def instance(self, name: str, profile_name: str, profiles: dict[str, dict[str, dict[str, Any]]]) -> Any:
        key = (name, profile_name)
        with self._lock:
            if key not in self._instances:
                md = self.dir(name)
                module_profiles = profiles.get(name, {})
                if profile_name not in module_profiles and profile_name != "default":
                    raise ModuleError(f"module {name!r} has no profile {profile_name!r} in the central configuration")
                self._instances[key] = load_module(md.path, module_profiles.get(profile_name, {}), profile_name=profile_name,
                                                   config_dir=self._config_dir)
            return self._instances[key]


class ProjectModules:
    """The module chosen for each module type under one project's configuration."""

    def __init__(self, library: ModuleLibrary, config: Config):
        self.library = library
        self.config = config
        self._by_type: dict[str, Any] = {}
        self._dirs: dict[str, ModuleDir] = {}
        for module_type in ALL_TYPES:
            choice = config.module_choice(module_type)
            if choice is None:
                continue
            md = library.dir(choice.module)
            if module_type not in md.manifest.provides:
                raise ModuleError(f"module {choice.module!r} is configured for {module_type} but does not provide it")
            self._dirs[module_type] = md

    @overload
    def get(self, module_type: Literal["version_control"]) -> VersionControl: ...
    @overload
    def get(self, module_type: Literal["harness"]) -> Harness: ...
    @overload
    def get(self, module_type: Literal["web_search"]) -> WebSearch: ...
    @overload
    def get(self, module_type: Literal["code_hosting"]) -> CodeHosting | None: ...
    @overload
    def get(self, module_type: Literal["issue_tracking"]) -> IssueTracking | None: ...
    @overload
    def get(self, module_type: Literal["project_management"]) -> ProjectManagement | None: ...
    @overload
    def get(self, module_type: Literal["sandbox"]) -> Sandbox | None: ...
    @overload
    def get(self, module_type: str) -> Any: ...

    def get(self, module_type: str) -> Any:
        """The module chosen for a module type, or None for an optional type with none chosen."""
        if module_type not in self._by_type:
            choice = self.config.module_choice(module_type)
            if choice is None:
                return None
            self._by_type[module_type] = self.library.instance(choice.module, choice.profile, self.config.profiles)
        return self._by_type[module_type]

    def has(self, module_type: str) -> bool:
        return module_type in self._dirs

    def module_dir(self, module_type: str) -> ModuleDir:
        """The module chosen for a module type: where it is installed and its manifest."""
        return self._dirs[module_type]

    def directory(self, module_type: str) -> Path | None:
        """Where the module chosen for a module type is installed, or None if none is chosen."""
        md = self._dirs.get(module_type)
        return md.path if md else None

    def load_all(self) -> None:
        """Load every configured module now, so a bad module is refused at startup."""
        for t in self._dirs:
            self.get(t)

    def _distinct(self) -> list[tuple[str, ModuleDir]]:
        seen: dict[str, tuple[str, ModuleDir]] = {}
        for t, md in self._dirs.items():
            seen.setdefault(md.name, (t, md))
        return list(seen.values())

    def checks(self) -> dict[str, ModuleCheck]:
        out: dict[str, ModuleCheck] = {}
        for t, md in self._distinct():
            for spec in md.manifest.checks:
                instance: SuppliesChecks = self.get(t)
                out[f"{md.name}.{spec.name}"] = (lambda inst, n: lambda item, arg: inst.check(n, item, arg))(instance, spec.name)
        return out

    def tools(self) -> dict[str, tuple[ToolSpec, str]]:
        """Tools modules supply for workers: name -> (spec, module type to call)."""
        out: dict[str, tuple[ToolSpec, str]] = {}
        for t, md in self._distinct():
            for spec in md.manifest.tools:
                out[spec.name] = (spec, t)
        return out
