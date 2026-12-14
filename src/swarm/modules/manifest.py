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

SettingType = Literal["string", "integer", "number", "boolean", "secret", "list", "mapping"]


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
    checks: list[CheckSpec] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    tests: str = "tests"

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", v):
            raise ValueError("module name must be lower case letters, digits, '-' or '_'")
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
