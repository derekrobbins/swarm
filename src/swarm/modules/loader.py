"""Finding, validating and loading modules.

Swarm validates a module's manifest and the profile it is given before running any of the
module's code, refuses a contract mismatch, and reports missing packages without
installing them.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swarm.errors import ModuleError
from swarm.modules.contracts import CONTRACT_VERSIONS
from swarm.modules.manifest import MANIFEST_NAME, Manifest, SettingSpec, read_manifest

BUILTIN_DIR = Path(__file__).parent / "builtin"


@dataclass(frozen=True)
class ModuleDir:
    path: Path
    manifest: Manifest
    builtin: bool

    @property
    def name(self) -> str:
        return self.manifest.name


def _module_dirs_in(source: Path) -> list[Path]:
    if (source / MANIFEST_NAME).is_file():
        return [source]
    if not source.is_dir():
        raise ModuleError(f"module source {source} is not a directory")
    return sorted(p for p in source.iterdir() if (p / MANIFEST_NAME).is_file())


def discover(sources: list[Path], include_builtin: bool = True) -> dict[str, ModuleDir]:
    """Every module available: the built-in ones, then each source from the central configuration."""
    found: dict[str, ModuleDir] = {}
    roots: list[tuple[Path, bool]] = [(BUILTIN_DIR, True)] if include_builtin else []
    roots += [(Path(s).expanduser(), False) for s in sources]
    for root, builtin in roots:
        for d in _module_dirs_in(root):
            m = read_manifest(d)
            if m.name in found:
                raise ModuleError(f"two modules are named {m.name!r}: {found[m.name].path} and {d}")
            found[m.name] = ModuleDir(path=d, manifest=m, builtin=builtin)
    return found


def check_contracts(md: ModuleDir) -> None:
    for module_type, version in md.manifest.provides.items():
        expected = CONTRACT_VERSIONS[module_type]
        if version != expected:
            raise ModuleError(
                f"module {md.name!r} implements {module_type} contract {version}, "
                f"but this Swarm speaks contract {expected}"
            )


def missing_packages(md: ModuleDir) -> list[str]:
    missing = []
    for pkg in md.manifest.requires:
        import_name = pkg.split("[")[0].split("=")[0].split(">")[0].split("<")[0].strip().replace("-", "_")
        if importlib.util.find_spec(import_name) is None:
            missing.append(pkg)
    return missing


def is_secret_ref(value: Any) -> bool:
    return isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ("env", "login")


_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "list": list,
    "mapping": dict,
}


def validate_profile(md: ModuleDir, profile_name: str, profile: dict[str, Any]) -> None:
    where = f"profile {profile_name!r} of module {md.name!r}"
    specs = md.manifest.settings
    unknown = sorted(set(profile) - set(specs))
    if unknown:
        raise ModuleError(f"{where}: unknown settings {', '.join(unknown)}")
    for key, spec in specs.items():
        if key not in profile:
            if spec.required:
                raise ModuleError(f"{where}: missing required setting {key!r}")
            continue
        _check_value(where, key, spec, profile[key])


def _check_value(where: str, key: str, spec: SettingSpec, value: Any) -> None:
    if spec.type == "secret":
        if not is_secret_ref(value):
            raise ModuleError(
                f"{where}: setting {key!r} is a secret; name where it comes from, "
                "such as {env: NAME} or {login: NAME}, never the value itself"
            )
        return
    if is_secret_ref(value):
        return
    expected = _TYPES[spec.type]
    if spec.type in ("integer", "number") and isinstance(value, bool):
        raise ModuleError(f"{where}: setting {key!r} must be {spec.type}")
    if not isinstance(value, expected):
        raise ModuleError(f"{where}: setting {key!r} must be {spec.type}")


def resolve_settings(md: ModuleDir, profile: dict[str, Any]) -> dict[str, Any]:
    """Apply defaults and resolve {env: NAME} references. {login: NAME} is passed to the module."""
    settings: dict[str, Any] = {}
    for key, spec in md.manifest.settings.items():
        value = profile.get(key, spec.default)
        if isinstance(value, dict) and set(value) == {"env"}:
            value = os.environ.get(value["env"])
        settings[key] = value
    return settings


def load_module(md: ModuleDir, profile_name: str, profile: dict[str, Any]) -> Any:
    """Validate and instantiate a module with one profile."""
    check_contracts(md)
    validate_profile(md, profile_name, profile)
    missing = missing_packages(md)
    if missing:
        raise ModuleError(
            f"module {md.name!r} needs packages that are not installed: {', '.join(missing)}"
        )
    file_name, factory_name = md.manifest.entry.split(":")
    entry_file = md.path / file_name
    if not entry_file.is_file():
        raise ModuleError(f"module {md.name!r}: entry file {entry_file} not found")
    mod_name = f"swarm_module_{md.name.replace('-', '_')}"
    if mod_name in sys.modules:
        py = sys.modules[mod_name]
    else:
        spec = importlib.util.spec_from_file_location(mod_name, entry_file)
        if spec is None or spec.loader is None:
            raise ModuleError(f"module {md.name!r}: cannot load {entry_file}")
        py = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = py
        try:
            spec.loader.exec_module(py)
        except Exception:
            del sys.modules[mod_name]
            raise
    factory = getattr(py, factory_name, None)
    if factory is None:
        raise ModuleError(f"module {md.name!r}: entry {md.manifest.entry} has no {factory_name}")
    return factory(resolve_settings(md, profile))
