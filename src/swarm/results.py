"""Result field types, each defined once as a Pydantic type.

A skill declares its result as named fields of these types. Swarm builds the result
schema from them, sends it to the model server, validates every result against it itself,
and records each field according to its type:

    text, text_list, boolean, integer, option, files   a fact named after the field
    kind, impact, title                                 the item's kind, impact or title
    questions                                           questions raised on the item
    findings                                            findings, kept only if their quote checks
    children                                            child items (decomposition)
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, field_validator, model_validator

from swarm.errors import ConfigError


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuestionOut(_Out):
    question: str = Field(min_length=1, description="The question, asked so it can be answered on its own.")
    options: list[str] = Field(min_length=2, description="The possible answers.")
    recommended: int = Field(ge=0, description="Index into options of the recommended answer.")
    tradeoffs: str = Field(description="The trade-offs between the options.")

    @model_validator(mode="after")
    def _recommended_in_range(self) -> QuestionOut:
        if self.recommended >= len(self.options):
            raise ValueError(f"recommended is {self.recommended} but there are only {len(self.options)} options")
        return self


class FindingOut(_Out):
    claim: str = Field(min_length=1, description="What the source establishes.")
    source: str = Field(
        min_length=1,
        description="A URL fetched during this job, or a file path in the repository with optional lines, "
        "as path/to/file.py:10-20.",
    )
    quote: str = Field(min_length=1, description="Text copied exactly from the source that supports the claim.")


class ChildOut(_Out):
    title: str = Field(min_length=1)
    description: str = Field(min_length=1, description="What this piece of work must achieve.")
    blocked_by: list[int] = Field(
        default_factory=list, description="Indexes of earlier children that must be done before this one."
    )


class FileOut(_Out):
    path: str = Field(min_length=1, description="Path relative to the repository root.")
    content: str

    @field_validator("path")
    @classmethod
    def _relative(cls, v: str) -> str:
        parts = v.replace("\\", "/").split("/")
        if v.startswith(("/", "\\")) or ".." in parts or (len(v) > 1 and v[1] == ":"):
            raise ValueError("path must be relative to the repository root and stay inside it")
        return v


def _children_type() -> Any:
    return Annotated[list[ChildOut], Field(min_length=1)]


FIELD_TYPES = (
    "text", "text_list", "boolean", "integer", "option", "files",
    "kind", "impact", "title", "questions", "findings", "children",
)


def _python_type(field_type: str, kinds: list[str]) -> Any:
    match field_type:
        case "text" | "title":
            return str
        case "text_list":
            return list[str]
        case "boolean":
            return bool
        case "integer":
            return int
        case "option":
            return int | None
        case "files":
            return list[FileOut]
        case "kind":
            return Literal[tuple(kinds)]  # type: ignore[valid-type]
        case "impact":
            return Annotated[int, Field(ge=1, le=5)]
        case "questions":
            return list[QuestionOut]
        case "findings":
            return list[FindingOut]
        case "children":
            return _children_type()
    raise ConfigError(f"unknown result field type {field_type!r}; expected one of {', '.join(FIELD_TYPES)}")


class FieldSpec(_Out):
    type: str
    description: str = ""


def parse_fields(raw: dict[str, Any], where: str) -> dict[str, FieldSpec]:
    fields: dict[str, FieldSpec] = {}
    for name, spec in (raw or {}).items():
        try:
            fs = FieldSpec(type=spec) if isinstance(spec, str) else FieldSpec.model_validate(spec)
        except ValidationError as e:
            raise ConfigError(f"{where}: field {name!r}: {e}") from e
        if fs.type not in FIELD_TYPES:
            raise ConfigError(f"{where}: field {name!r} has unknown type {fs.type!r}; expected one of {', '.join(FIELD_TYPES)}")
        fields[name] = fs
    return fields


def build_schema(name: str, fields: dict[str, FieldSpec], kinds: list[str]) -> type[BaseModel]:
    definitions: dict[str, Any] = {}
    for field_name, fs in fields.items():
        definitions[field_name] = (_python_type(fs.type, kinds), Field(description=fs.description or None))
    model = create_model(f"{name.title().replace('-', '')}Result", __config__=ConfigDict(extra="forbid"), **definitions)

    children = [n for n, fs in fields.items() if fs.type == "children"]
    if children:
        original = model

        class _WithChildren(original):  # type: ignore[valid-type, misc]
            @model_validator(mode="after")
            def _blockers_point_backwards(self) -> Any:
                for field_name in children:
                    kids = getattr(self, field_name)
                    for i, child in enumerate(kids):
                        for b in child.blocked_by:
                            if not 0 <= b < i:
                                raise ValueError(f"{field_name}[{i}].blocked_by may only name earlier children, not {b}")
                return self

        _WithChildren.__name__ = original.__name__
        model = _WithChildren
    return model
