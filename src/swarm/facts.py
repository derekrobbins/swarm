"""Facts: the facts table and the fact types.

The state machine's `facts:` table defines every fact once: its type and description (ADR
0008). A step names the facts it writes; Swarm builds the result schema from their
definitions, validates every result against it itself, and records each fact.

Each fact type is defined once, here, as everything Swarm does with a fact of that type:
the shape a worker must return, what its entry in the facts table may say, what else a
returned value must satisfy, and how the value is recorded.

    text, text_list, boolean, integer, data,   the fact (data: any JSON object)
    files
    items                                      the fact: numbers of other items in the same
                                               project, outside this item's own tree
    option                                     the chosen entry of the list held by the
                                               fact named in `choices`
    one_of                                     one of the strings listed in `values`
    pieces                                     a list of pieces, each a title, a description
                                               and the facts listed in `carries`
    kind, impact, title                        the item's kind, impact or title
    findings                                   the fact, keeping only findings whose quote checks
    questions                                  one child item per question (see `creates`)
    children                                   child items (decomposition; see `creates`)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model, field_validator, model_validator

from swarm.errors import ConfigError, Stall, SwarmError
from swarm.findings import check_quote

if TYPE_CHECKING:
    from swarm.config import Config
    from swarm.db import Db
    from swarm.items import ItemContext, Lifecycle


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# What a worker returns


class QuestionOut(_Strict):
    question: str = Field(min_length=1, description="The question, asked so it can be answered on its own.")
    options: list[str] = Field(min_length=2, description="The possible answers.")
    recommended: int = Field(ge=0, description="Index into options of the recommended answer.")
    tradeoffs: str = Field(description="The trade-offs between the options.")

    @model_validator(mode="after")
    def _recommended_in_range(self) -> QuestionOut:
        if self.recommended >= len(self.options):
            raise ValueError(f"recommended is {self.recommended} but there are only {len(self.options)} options")
        return self


class FindingOut(_Strict):
    claim: str = Field(min_length=1, description="What the source establishes.")
    source: str = Field(
        min_length=1,
        description="A URL fetched during this job, or a file path in the repository with optional lines, "
        "as path/to/file.py:10-20.",
    )
    quote: str = Field(min_length=1, description="Text copied exactly from the source that supports the claim.")


class ChildOut(_Strict):
    title: str = Field(min_length=1)
    description: str = Field(min_length=1, description="What this piece of work must achieve.")
    blockers: list[int] = Field(
        default_factory=list, description="Indexes of earlier children that must be done before this one."
    )


class FileOut(_Strict):
    path: str = Field(min_length=1, description="Path relative to the repository root.")
    content: str

    @field_validator("path")
    @classmethod
    def _relative(cls, v: str) -> str:
        parts = v.replace("\\", "/").split("/")
        if v.startswith(("/", "\\")) or ".." in parts or (len(v) > 1 and v[1] == ":"):
            raise ValueError("path must be relative to the repository root and stay inside it")
        return v


# The facts table


class FilesFirst(_Strict):
    """Make the first child carry the parent's drafted files, blocking its siblings."""

    fact: str
    title: str
    state: str
    facts: dict[str, Any] = Field(default_factory=dict)


class Creates(_Strict):
    """Where the items a `questions` or `children` fact creates go."""

    state: str
    kind: str | None = None  # default: the parent's kind
    parts: dict[str, str] = Field(default_factory=dict)  # questions: the fact each part is recorded as
    files_first: FilesFirst | None = None  # children only
    depth_limited: bool = True  # children only: whether creating them counts toward the depth limit


class FactDef(_Strict):
    type: str
    description: str = ""
    choices: str | None = None  # option: the fact holding the list to choose from
    values: list[str] | None = None  # one_of: what the fact may hold
    carries: list[str] = Field(default_factory=list)  # pieces: the facts each piece carries
    creates: Creates | None = None  # questions and children
    mark: str | None = None  # any type: shown in status while the fact is not empty


# Recording


@dataclass
class Piece:
    """One child to create: its title (or none, to use the description), what it must
    achieve, the indexes of earlier pieces that block it, and facts to set on it."""

    title: str | None
    description: str
    blockers: list[int] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass
class Recording:
    """Where values are recorded: an item, through the item lifecycle, on behalf of one
    worker run in one working copy (or of neither, for Swarm's own actions)."""

    item: ItemContext
    items: Lifecycle
    run_id: int | None = None
    working_copy: Path | None = None

    @property
    def db(self) -> Db:
        return self.item.db

    @property
    def config(self) -> Config:
        return self.item.project.config


class FactType:
    """Everything Swarm does with facts of one type. The defaults are those of a plain
    fact: any entry in the table is fine, any value of the right shape is accepted, and the
    value is recorded as it is."""

    takes_choices = False  # its entry names, in `choices`, the fact holding a list
    takes_values = False  # its entry lists, in `values`, what the fact may hold
    takes_carries = False  # its entry names, in `carries`, the facts each piece carries
    creates_items = False  # its entry says, in `creates`, where the items it creates go
    raises_questions = False  # the items it creates are decisions about the item, not work
    yes_no = False  # the operator sets it by answering yes or no

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        """The type a worker's value must have, for the result schema."""
        raise NotImplementedError

    def description(self, fact: FactDef) -> str:
        return fact.description

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        """Refuse an entry in the facts table that this type cannot honour."""

    def problems(self, r: Recording, name: str, value: Any) -> list[str]:
        """What is wrong with a well-shaped value, in words the worker can act on."""
        return []

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        """Record a worker's value; `plain` is the same value as plain data."""
        r.db.set_fact(r.item.id, name, plain, r.run_id)

    def answer(self, text: str | None, option: int | None, choices: list[Any] | None) -> Any:
        """The value the operator means by their own text or by the number of a choice."""
        if (option is None) == (text is None or not text.strip()):
            raise SwarmError("give one of an option number or your own text")
        if option is None:
            assert text is not None
            return text.strip()
        if not choices:
            raise SwarmError("there are no options to choose from; give your own text")
        if not 1 <= option <= len(choices):
            raise SwarmError(f"choose an option from 1 to {len(choices)}")
        return choices[option - 1]


class Plain(FactType):
    def __init__(self, shape: Any):
        self._shape = shape

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return self._shape


class Boolean(Plain):
    yes_no = True

    def __init__(self) -> None:
        super().__init__(bool)

    def answer(self, text: str | None, option: int | None, choices: list[Any] | None) -> Any:
        word = (text or "").strip().lower()
        if option is not None or word not in ("yes", "no"):
            raise SwarmError("answer yes or no")
        return word == "yes"


class Files(Plain):
    def __init__(self) -> None:
        super().__init__(list[FileOut])

    @staticmethod
    def write_into(root: Path, value: list[dict[str, str]]) -> None:
        """Write a recorded value's files under root."""
        for f in value:
            target = root / f["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f["content"], encoding="utf-8")


class Items(Plain):
    """Numbers of other items of the same project, outside this item's own tree."""

    def __init__(self) -> None:
        super().__init__(list[int])

    def problems(self, r: Recording, name: str, value: Any) -> list[str]:
        from swarm.items import ItemContext

        project = r.item.project
        own = set(ItemContext(r.db, project, r.item.top_id()).tree())
        problems = []
        for item_id in value:
            row = r.db.item(item_id)
            if row is None or row["project_id"] != project.row["id"]:
                problems.append(f"{name}: there is no item {item_id} in this project")
            elif item_id in own:
                problems.append(f"{name}: item {item_id} is part of this item's own work")
        return problems


class Option(FactType):
    """The chosen entry of the list another fact holds."""

    takes_choices = True

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return int | None

    def description(self, fact: FactDef) -> str:
        return f"{fact.description} Index (from 0) into {fact.choices}, or null if none fits.".strip()

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        if fact.choices not in config.facts:
            raise ConfigError(f"{where} chooses from {fact.choices!r}, which is not a fact")

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        assert fact.choices is not None
        choices = r.db.facts(r.item.id).get(fact.choices) or []
        chosen = choices[value] if value is not None and 0 <= value < len(choices) else None
        r.db.set_fact(r.item.id, name, chosen, r.run_id)


class OneOf(FactType):
    """One of the strings the entry lists in `values`."""

    takes_values = True

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        assert fact.values
        return Literal[tuple(fact.values)]  # type: ignore[valid-type]

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        if not fact.values:
            raise ConfigError(f"{where}: a fact of type one_of needs `values`, the strings it may hold")


class Pieces(FactType):
    """Pieces of work described but not yet created: each a title, a description and the
    facts the entry names in `carries`, recorded as plain data."""

    takes_carries = True

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return list[piece_model(fact, kinds, table)]  # type: ignore[misc]

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        for name in fact.carries:
            carried = _in_table(config, name, f"{where}: carries")
            # A carried value is set on the child as it is, so only types recorded as they are may be carried.
            if name in ("title", "description") or type(fact_type(carried)) not in (Plain, Boolean, OneOf):
                raise ConfigError(f"{where}: a piece cannot carry {name!r}; it may carry only facts recorded as they are "
                                  "(text, text_list, boolean, integer, data or one_of), other than title and description")


def piece_model(fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> type[BaseModel]:
    """What one piece of a pieces fact must hold."""
    fields: dict[str, Any] = {
        "title": (str, Field(min_length=1, description="A short title, under 60 characters.")),
        "description": (str, Field(min_length=1, description="What this piece must establish or achieve, and why.")),
    }
    for carried in fact.carries:
        f = table[carried]
        fields[carried] = (fact_type(f).shape(f, kinds, table), Field(description=fact_type(f).description(f) or None))
    return create_model("Piece", __config__=ConfigDict(extra="forbid"), **fields)


class OnItem(FactType):
    """The item's own kind, title or impact rather than a fact."""

    def __init__(self, what: Literal["kind", "title", "impact"]):
        self.what = what

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        if self.what == "kind":
            return Literal[tuple(kinds)]  # type: ignore[valid-type]
        return Annotated[int, Field(ge=1, le=5)] if self.what == "impact" else str

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        if self.what == "impact" and r.item.row["impact_override"] is not None:
            # The operator's impact stands; the worker's judgment is still recorded.
            r.db.set_fact(r.item.id, name, value, r.run_id)
        else:
            r.items.describe(r.item.id, **{self.what: value})


class Findings(FactType):
    """Findings, of which only those whose quote is found in its source are kept (ADR 0006)."""

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return list[FindingOut]

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        db, item_id = r.db, r.item.id
        kept = []
        for f in value:
            ok, reason = check_quote(f.source, f.quote, r.working_copy, lambda url: db.fetched(item_id, url))
            db.add_finding(item_id, r.run_id, name, f.claim, f.source, f.quote, ok, reason)
            if ok:
                kept.append({"claim": f.claim, "source": f.source, "quote": f.quote})
        db.set_fact(item_id, name, kept, r.run_id)


class _Creating(FactType):
    creates_items = True

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        creates = fact.creates
        assert creates is not None
        if creates.state not in config.states:
            raise ConfigError(f"{where}: created items enter unknown state {creates.state!r}")
        if creates.kind is not None and creates.kind not in config.kinds:
            raise ConfigError(f"{where}: created items get kind {creates.kind!r}, which is not in kinds")


QUESTION_PARTS = ("options", "recommended", "tradeoffs")


class Questions(_Creating):
    """Each question becomes a child item, its parts recorded as the facts `parts` names."""

    raises_questions = True

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return list[QuestionOut]

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        super().check(config, where, fact)
        creates = fact.creates
        assert creates is not None
        if creates.files_first is not None:
            raise ConfigError(f"{where}: questions have no `files_first`")
        unknown = sorted(set(creates.parts) - set(QUESTION_PARTS))
        if unknown:
            raise ConfigError(f"{where}: unknown question parts {', '.join(unknown)}; expected {', '.join(QUESTION_PARTS)}")
        for target in creates.parts.values():
            _in_table(config, target, f"{where}: parts")

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        creates, row = fact.creates, r.item.row
        assert creates is not None
        for q in value:
            question_id = r.items.create(row["project_id"], q.question, creates.state, kind=creates.kind, parent=row, via=name)
            parts = {"options": q.options, "recommended": q.options[q.recommended], "tradeoffs": q.tradeoffs}
            for part, target in creates.parts.items():
                r.db.set_fact(question_id, target, parts[part])


def _blockers_point_backwards(children: list[ChildOut]) -> list[ChildOut]:
    for i, child in enumerate(children):
        for b in child.blockers:
            if not 0 <= b < i:
                raise ValueError(f"child {i}'s blockers may only name earlier children, not {b}")
    return children


class Children(_Creating):
    """Decomposition: each piece becomes a child entering the state `creates` names, with
    blockers on earlier pieces, after any drafted files."""

    def shape(self, fact: FactDef, kinds: list[str], table: dict[str, FactDef]) -> Any:
        return Annotated[list[ChildOut], Field(min_length=1), AfterValidator(_blockers_point_backwards)]

    def check(self, config: Config, where: str, fact: FactDef) -> None:
        super().check(config, where, fact)
        creates = fact.creates
        assert creates is not None
        if creates.parts:
            raise ConfigError(f"{where}: children have no `parts`")
        ff = creates.files_first
        if ff is not None:
            if not isinstance(fact_type(_in_table(config, ff.fact, f"{where}: files_first")), Files):
                raise ConfigError(f"{where}: files_first.fact must be a fact of type files")
            if ff.state not in config.states:
                raise ConfigError(f"{where}: files_first enters unknown state {ff.state!r}")
            for k in ff.facts:
                _in_table(config, k, f"{where}: files_first.facts")

    def record(self, r: Recording, name: str, fact: FactDef, value: Any, plain: Any) -> None:
        self.create(r, name, fact, [Piece(c.title, c.description, c.blockers) for c in value])

    def create(self, r: Recording, name: str, fact: FactDef, pieces: list[Piece], kind: str | None = None) -> None:
        creates = fact.creates
        assert creates is not None
        db, row = r.db, r.item.row
        limit = r.config.limits.depth_limit
        if creates.depth_limited and row["depth"] + 1 > limit:
            raise Stall(f"decomposition depth limit reached ({limit})")
        first: int | None = None
        ff = creates.files_first
        facts = db.facts(r.item.id)
        if ff and facts.get(ff.fact):
            # The drafted files go in first, in their own child that every other child waits for.
            first = r.items.create(row["project_id"], ff.title, ff.state, kind=creates.kind, title=ff.title, parent=row, via=name)
            db.set_fact(first, ff.fact, facts[ff.fact])
            for k, v in ff.facts.items():
                db.set_fact(first, k, v)
            db.set_fact(r.item.id, ff.fact, None)
        created: list[int] = []
        for piece in pieces:
            child_id = r.items.create(
                row["project_id"], piece.description, creates.state, kind=kind or creates.kind, title=piece.title,
                parent=row, via=name,
            )
            for k, v in piece.facts.items():
                db.set_fact(child_id, k, v)
            for b in piece.blockers:
                db.add_blocker(child_id, created[b], name)
            if first is not None:
                db.add_blocker(child_id, first, name)
            created.append(child_id)


TYPES: dict[str, FactType] = {
    "text": Plain(str),
    "text_list": Plain(list[str]),
    "boolean": Boolean(),
    "integer": Plain(int),
    "data": Plain(dict[str, Any]),
    "files": Files(),
    "items": Items(),
    "option": Option(),
    "one_of": OneOf(),
    "pieces": Pieces(),
    "kind": OnItem("kind"),
    "impact": OnItem("impact"),
    "title": OnItem("title"),
    "findings": Findings(),
    "questions": Questions(),
    "children": Children(),
}


def fact_type(fact: FactDef) -> FactType:
    return TYPES[fact.type]


def _in_table(config: Config, name: str, where: str) -> FactDef:
    if name not in config.facts:
        raise ConfigError(f"{where} names fact {name!r}, which is not in the facts table")
    return config.facts[name]


def _those(flag: str) -> str:
    return " and ".join(n for n, t in TYPES.items() if getattr(t, flag))


def check_fact(config: Config, name: str, fact: FactDef) -> None:
    """Refuse an entry in the facts table that its type cannot honour."""
    where = f"fact {name!r}"
    if fact.type not in TYPES:
        raise ConfigError(f"{where} has unknown type {fact.type!r}; expected one of {', '.join(TYPES)}")
    kind = TYPES[fact.type]
    if kind.takes_choices != (fact.choices is not None):
        raise ConfigError(f"{where}: `choices` names the fact holding the list; {_those('takes_choices')} has one, and nothing else")
    if kind.creates_items != (fact.creates is not None):
        raise ConfigError(f"{where}: `creates` says where created items go; {_those('creates_items')} have it, and nothing else")
    if fact.values is not None and not kind.takes_values:
        raise ConfigError(f"{where}: `values` lists what the fact may hold; {_those('takes_values')} has it, and nothing else")
    if fact.carries and not kind.takes_carries:
        raise ConfigError(f"{where}: `carries` names the facts each piece carries; {_those('takes_carries')} has it, and nothing else")
    kind.check(config, where, fact)


def build_schema(name: str, fields: dict[str, FactDef], kinds: list[str], table: dict[str, FactDef]) -> type[BaseModel]:
    """The schema of a result that writes these facts, defined in the facts table `table`."""
    definitions: dict[str, Any] = {
        n: (fact_type(f).shape(f, kinds, table), Field(description=fact_type(f).description(f) or None)) for n, f in fields.items()
    }
    return create_model(f"{name.title().replace('-', '')}Result", __config__=ConfigDict(extra="forbid"), **definitions)


def check_result(r: Recording, writes: list[str], result: BaseModel) -> str | None:
    """What a schema cannot say is wrong with a result, as feedback for the worker; None if nothing is."""
    problems = [p for name in writes for p in fact_type(r.config.facts[name]).problems(r, name, getattr(result, name))]
    return "Your result cannot be accepted:\n" + "\n".join(f"- {p}" for p in problems) if problems else None


def record_result(r: Recording, writes: list[str], result: BaseModel) -> None:
    """Record each fact a validated result writes, as its type records it."""
    plain = result.model_dump(mode="json")
    for name in writes:
        fact = r.config.facts[name]
        fact_type(fact).record(r, name, fact, getattr(result, name), plain[name])


def create_children(r: Recording, via: str, pieces: list[Piece], kind: str | None = None) -> None:
    """Create child items through the children fact `via`, as a worker writing it would."""
    fact = r.config.facts[via]
    kind_of = fact_type(fact)
    assert isinstance(kind_of, Children)
    kind_of.create(r, via, fact, pieces, kind)


def write_files(root: Path, value: list[dict[str, str]]) -> None:
    """Write a recorded files fact's files under root."""
    Files.write_into(root, value)
