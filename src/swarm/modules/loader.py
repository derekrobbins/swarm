"""Finding, validating and loading modules.

`load_module` takes a module's directory and a profile and returns the module, ready to
use. Before running any of the module's code it validates the manifest and the profile,
refuses a contract mismatch, and reports missing packages without installing them.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swarm.errors import ModuleError
from swarm.modules.contracts import CONTRACT_VERSIONS
from swarm.modules.manifest import MANIFEST_NAME, Manifest, SettingSpec, read_manifest


@dataclass(frozen=True)
class ModuleDir:
    """A module's directory and the manifest read from it."""

    path: Path
    manifest: Manifest

    @property
    def name(self) -> str:
        return self.manifest.name


def module_dir(path: Path) -> ModuleDir:
    return ModuleDir(path=path, manifest=read_manifest(path))


def _module_dirs_in(source: Path) -> list[Path]:
    if (source / MANIFEST_NAME).is_file():
        return [source]
    if not source.is_dir():
        raise ModuleError(f"module source {source} is not a directory")
    return sorted(p for p in source.iterdir() if (p / MANIFEST_NAME).is_file())


def discover(sources: list[Path]) -> dict[str, ModuleDir]:
    """Every module in the given sources, each of which is one module's directory or a
    directory holding modules. No module is available that a source does not hold."""
    found: dict[str, ModuleDir] = {}
    for root in sources:
        for d in _module_dirs_in(root):
            md = module_dir(d)
            if md.name in found:
                raise ModuleError(f"two modules are named {md.name!r}: {found[md.name].path} and {d}")
            found[md.name] = md
    return found


def check_contracts(md: ModuleDir) -> None:
    for module_type, version in md.manifest.provides.items():
        expected = CONTRACT_VERSIONS[module_type]
        if version != expected:
            raise ModuleError(
                f"module {md.name!r} implements {module_type} contract {version}, "
                f"but this Swarm speaks contract {expected}"
            )


def preflight(md: ModuleDir) -> None:
    """Refuse a module that cannot run here: it speaks another contract, or needs packages
    that are not installed."""
    check_contracts(md)
    missing = missing_packages(md)
    if missing:
        raise ModuleError(f"module {md.name!r} needs packages that are not installed: {', '.join(missing)}")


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
    "path": str,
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


def validate_options(md: ModuleDir, where: str, options: dict[str, Any]) -> None:
    """Refuse options the module does not declare, or whose values are of the wrong type."""
    specs = md.manifest.options
    unknown = sorted(set(options) - set(specs))
    if unknown:
        declared = ", ".join(sorted(specs)) or "none"
        raise ModuleError(f"{where}: module {md.name!r} has no option {', '.join(unknown)} (it declares: {declared})")
    for key, value in options.items():
        _check_value(f"{where}, module {md.name!r}", key, specs[key], value, "option")
    for key, spec in specs.items():
        if spec.required and key not in options:
            raise ModuleError(f"{where}: module {md.name!r} needs option {key!r}")


def _check_value(where: str, key: str, spec: SettingSpec, value: Any, noun: str = "setting") -> None:
    if spec.type == "secret":
        if not is_secret_ref(value):
            raise ModuleError(
                f"{where}: {noun} {key!r} is a secret; name where it comes from, "
                "such as {env: NAME} or {login: NAME}, never the value itself"
            )
        return
    if is_secret_ref(value):
        return
    expected = _TYPES[spec.type]
    if spec.type in ("integer", "number") and isinstance(value, bool):
        raise ModuleError(f"{where}: {noun} {key!r} must be {spec.type}")
    if not isinstance(value, expected):
        raise ModuleError(f"{where}: {noun} {key!r} must be {spec.type}")


def resolve_settings(md: ModuleDir, profile: dict[str, Any], environ: Mapping[str, str],
                     config_dir: Path | None = None, profile_name: str = "default") -> dict[str, Any]:
    """Apply defaults, resolve {env: NAME} references from environ, and resolve path settings
    against config_dir, the central configuration's directory. {login: NAME} is passed to the module."""
    settings: dict[str, Any] = {}
    for key, spec in md.manifest.settings.items():
        value = profile.get(key, spec.default)
        if isinstance(value, dict) and set(value) == {"env"}:
            value = environ.get(value["env"])
        if spec.type == "path" and isinstance(value, str):
            value = _resolve_path(f"profile {profile_name!r} of module {md.name!r}", key, value, config_dir)
        settings[key] = value
    return settings


def _resolve_path(where: str, key: str, value: str, config_dir: Path | None) -> str:
    """A path setting with {config_dir} replaced and ~ expanded. Module settings are only
    written in the central configuration (ADR 0007), so no project's place may be named."""
    known = {} if config_dir is None else {"config_dir": str(config_dir)}
    try:
        value = value.format_map(known)
    except (KeyError, IndexError, ValueError) as e:
        may = "it may name {config_dir}" if known else "no central configuration directory was given"
        raise ModuleError(f"{where}: setting {key!r} names a place Swarm does not know here; {may}") from e
    return str(Path(value).expanduser())


def load_module(directory: Path, profile: dict[str, Any] | None = None, *, profile_name: str = "default",
                environ: Mapping[str, str] | None = None, config_dir: Path | None = None) -> Any:
    """The module in `directory`, made with one profile of settings. `profile_name` is only
    how the profile is named in a refusal; `environ` is where {env: NAME} secrets come
    from, the process environment unless given; `config_dir` is the central configuration's
    directory, which a path setting may start from."""
    md = module_dir(directory)
    profile = profile or {}
    check_contracts(md)
    validate_profile(md, profile_name, profile)
    settings = resolve_settings(md, profile, os.environ if environ is None else environ, config_dir, profile_name)
    preflight(md)
    file_name, factory_name = md.manifest.entry.split(":")
    entry_file = md.path / file_name
    if not entry_file.is_file():
        raise ModuleError(f"module {md.name!r}: entry file {entry_file} not found")
    # Named for where the code is, so two modules of one name never share code.
    where = hashlib.sha1(str(entry_file.resolve()).encode()).hexdigest()[:10]
    mod_name = f"swarm_module_{md.name.replace('-', '_')}_{where}"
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
    return factory(settings)
