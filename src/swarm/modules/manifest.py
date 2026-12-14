"""The standard module format: a directory with a module.yaml manifest at its root."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from swarm.errors import ModuleError
from swarm.modules.contracts import ALL_TYPES

MANIFEST_NAME = "module.yaml"

# A "path" is a string naming a file or directory. It may start from {config_dir}, the
# central configuration's directory, or from ~.
SettingType = Literal["string", "integer", "number", "boolean", "secret", "list", "mapping", "path"]


class SettingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: SettingType
    default: Any = None
    required: bool = False
    description: str = ""


class ToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class CheckSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    description: str = ""
    args: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    version: str
    description: str = ""
    provides: dict[str, int]
    entry: str
    requires: list[str] = Field(default_factory=list)
    settings: dict[str, SettingSpec] = Field(default_factory=dict)
    options: dict[str, SettingSpec] = Field(default_factory=dict)  # what a step may give a worker's run
    checks: list[CheckSpec] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    tests: str = "tests"

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", v):
            raise ValueError("module name must be lower case letters, digits, '-' or '_'")
        return v

    @field_validator("options")
    @classmethod
    def _options(cls, v: dict[str, SettingSpec]) -> dict[str, SettingSpec]:
        secret = sorted(k for k, spec in v.items() if spec.type == "secret")
        if secret:
            raise ValueError(f"an option is written in a configuration file, so it cannot be a secret: {', '.join(secret)}")
        path = sorted(k for k, spec in v.items() if spec.type == "path")
        if path:
            raise ValueError(f"an option is given to the module as written, so it cannot be a path: {', '.join(path)}")
        default = sorted(k for k, spec in v.items() if "default" in spec.model_fields_set)
        if default:
            raise ValueError(f"an option is given to the module as written, so it has no default: {', '.join(default)}")
        return v

    @field_validator("provides")
    @classmethod
    def _provides(cls, v: dict[str, int]) -> dict[str, int]:
        if not v:
            raise ValueError("a module must provide at least one module type")
        unknown = sorted(set(v) - set(ALL_TYPES))
        if unknown:
            raise ValueError(f"unknown module types: {', '.join(unknown)}")
        return v

    @field_validator("entry")
    @classmethod
    def _entry(cls, v: str) -> str:
        if not re.fullmatch(r"[\w./-]+\.py:\w+", v):
            raise ValueError("entry must look like 'file.py:factory'")
        return v


def read_manifest(module_dir: Path) -> Manifest:
    path = module_dir / MANIFEST_NAME
    if not path.is_file():
        raise ModuleError(f"{module_dir}: no {MANIFEST_NAME}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return Manifest.model_validate(data)
    except (yaml.YAMLError, ValidationError) as e:
        raise ModuleError(f"{path}: invalid manifest: {e}") from e
