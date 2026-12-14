"""Fact types, each defined once as a Pydantic type, and the facts table that uses them.

The state machine's `facts:` table defines every fact once: its type and description.
A step names the facts it writes; Swarm builds the result schema from their definitions,
sends it to the model server, validates every result against it itself, and records each
fact according to its type:

    text, text_list, boolean, integer, data,   the fact (data: any JSON object)
    files
    items                                      the fact: numbers of other items in the same
                                               project, outside this item's own tree
    option                                     the chosen entry of the list held by the
                                               fact named in `choices`
    kind, impact, title                        the item's kind, impact or title
    findings                                   the fact, keeping only findings whose quote checks
    questions                                  one child item per question (see `creates`)
    children                                   child items (decomposition; see `creates`)
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator, model_validator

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
    blockers: list[int] = Field(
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
    "text", "text_list", "boolean", "integer", "data", "option", "files", "items",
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
        case "items":
            return list[int]
        case "data":
            return dict[str, Any]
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


CREATING_TYPES = ("questions", "children")
QUESTION_PARTS = ("options", "recommended", "tradeoffs")


class FilesFirst(_Out):
    """Make the first child carry the parent's drafted files, blocking its siblings."""

    fact: str
    title: str
    state: str
    facts: dict[str, Any] = Field(default_factory=dict)


class Creates(_Out):
    """Where the items a `questions` or `children` fact creates go."""

    state: str
    kind: str | None = None  # default: the parent's kind
    parts: dict[str, str] = Field(default_factory=dict)  # questions: the fact each part is recorded as
    files_first: FilesFirst | None = None  # children only


class FactDef(_Out):
    type: str
    description: str = ""
    choices: str | None = None  # option: the fact holding the list to choose from
    creates: Creates | None = None  # questions and children

    def check(self, name: str) -> None:
        where = f"fact {name!r}"
        if self.type not in FIELD_TYPES:
            raise ConfigError(f"{where} has unknown type {self.type!r}; expected one of {', '.join(FIELD_TYPES)}")
        if (self.type == "option") != (self.choices is not None):
            raise ConfigError(f"{where}: `choices` names the fact holding the list, and only an option has one")
        if (self.type in CREATING_TYPES) != (self.creates is not None):
            raise ConfigError(f"{where}: `creates` says where created items go, and only questions and children have it")
        if self.creates is not None:
            if self.type != "questions" and self.creates.parts:
                raise ConfigError(f"{where}: only questions have `parts`")
            unknown = sorted(set(self.creates.parts) - set(QUESTION_PARTS))
            if unknown:
                raise ConfigError(f"{where}: unknown question parts {', '.join(unknown)}; expected {', '.join(QUESTION_PARTS)}")
            if self.type != "children" and self.creates.files_first is not None:
                raise ConfigError(f"{where}: only children have `files_first`")


def build_schema(name: str, fields: dict[str, FactDef], kinds: list[str]) -> type[BaseModel]:
    definitions: dict[str, Any] = {}
    for field_name, fs in fields.items():
        description = fs.description
        if fs.type == "option":
            description = f"{description} Index (from 0) into {fs.choices}, or null if none fits.".strip()
        definitions[field_name] = (_python_type(fs.type, kinds), Field(description=description or None))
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
                        for b in child.blockers:
                            if not 0 <= b < i:
                                raise ValueError(f"{field_name}[{i}].blockers may only name earlier children, not {b}")
                return self

        _WithChildren.__name__ = original.__name__
        model = _WithChildren
    return model
