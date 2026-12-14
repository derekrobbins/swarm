"""One item as the engine and the commands see it: its view for requirements, the inputs a
worker gets, and routing it to its next state."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml

from swarm.db import Db
from swarm.machine import ItemView, Related, route
from swarm.project import ProjectContext


def effective_impact(row: Any) -> int | None:
    """The operator's impact if they set one, else the worker's."""
    return row["impact_override"] or row["impact"]


def item_label(row: Any, width: int = 80) -> str:
    """The item's title, or the first line of its request when it has none yet."""
    return (row["title"] or row["request"]).splitlines()[0][:width]


@dataclass
class Piece:
    """One child to create: its title (or none, to use the description), what it must
    achieve, and the indexes of earlier pieces that block it."""

    title: str | None
    description: str
    blockers: list[int] = field(default_factory=list)


class ItemContext:
    def __init__(self, db: Db, project: ProjectContext, item_id: int):
        self.db = db
        self.project = project
        self.id = item_id

    @property
    def row(self) -> Any:
        row = self.db.item(self.id)
        assert row is not None
        return row

    def ancestors(self) -> list[int]:
        """From the top-level item down to this item's parent."""
        chain: list[int] = []
        row = self.db.item(self.id)
        while row is not None and row["parent_id"] is not None:
            chain.append(row["parent_id"])
            row = self.db.item(row["parent_id"])
        return list(reversed(chain))

    def top_id(self) -> int:
        chain = self.ancestors()
        return chain[0] if chain else self.id

    def tree(self) -> list[int]:
        """This item and all its descendants."""
        out, stack = [], [self.id]
        while stack:
            item_id = stack.pop()
            out.append(item_id)
            stack.extend(c["id"] for c in self.db.children(item_id))
        return sorted(out)

    def is_finished(self) -> bool:
        state = self.project.config.states.get(self.row["state"])
        return state is None or state.is_terminal

    def is_question(self) -> bool:
        """Created by a fact of type questions: a decision about another item, not work."""
        via = self.row["via"]
        fact = self.project.config.facts.get(via) if via else None
        return fact is not None and fact.type == "questions"

    def in_flight(self) -> list[int]:
        """The project's in-flight work outside this item's own tree: every item, finished or
        not, under a top-level item that is not finished, leaving out questions."""
        own = self.top_id()
        out: list[int] = []
        for row in self.db.items(self.project.row["id"]):
            if row["parent_id"] is not None or row["id"] == own:
                continue
            top = self._other(row["id"])
            if top.is_finished():
                continue
            out.extend(i for i in top.tree() if not self._other(i).is_question())
        return sorted(out)
    def view(self) -> ItemView:
        db, row = self.db, self.row
        return ItemView(
            id=self.id,
            kind=row["kind"],
            state=row["state"],
            impact=effective_impact(row),
            parent_id=row["parent_id"],
            origin=row["origin"],
            depth=row["depth"],
            facts=db.facts(self.id),
            children=[Related(c["state"], c["via"]) for c in db.children(self.id)],
            blockers=[Related(b["state"], b["blocker_via"]) for b in db.blockers(self.id)],
        )

    def route(self, from_state: str, reason: str) -> str | None:
        """Move the item to the first next state whose requirements pass, or stall it."""
        db, config = self.db, self.project.config
        routed = route(config.states, self.view(), from_state, self.project.checks)
        if routed.target is None:
            tried = ", ".join(routed.tried) or "every target"
            db.stall(self.id, f"no state it may enter after {from_state!r}; requirements failed for {tried}")
            return None
        limit = config.visit_limit(routed.target)
        if db.visits(self.id, routed.target) >= limit:
            db.stall(self.id, f"visit limit reached: entered {routed.target!r} {limit} times")
            return None
        origin = from_state if config.states[routed.target].records_origin else None
        if not db.move(self.id, from_state, routed.target, reason, origin=origin):
            return None
        # Items that may be waiting on this one look again.
        parent = self.row["parent_id"]
        for other in [self.id, *([parent] if parent is not None else []), *db.dependents(self.id)]:
            db.set_item(other, rest_until=0)
        return routed.target

    # Inputs

    def render_inputs(self, names: list[str]) -> str:
        """Only what a step reads, so a small context window is not spent on history."""
        parts: list[str] = []
        for name in names:
            value = self.input_value(name)
            if value is None or value == [] or value == "":
                continue
            text = value if isinstance(value, str) else yaml.safe_dump(value, sort_keys=False, allow_unicode=True).strip()
            parts.append(f"## {name}\n\n{text}")
        return "\n\n".join(parts) if parts else "(no inputs)"

    def input_value(self, name: str) -> Any:
        """An item property or fact; `parent.x`; or, for each of several related items,
        `ancestors.x`, `in_flight.x` (the project's in-flight work) or `<fact>.x` (the
        children that fact created)."""
        row = self.row
        head, _, rest = name.partition(".")
        if rest and head == "parent":
            return None if row["parent_id"] is None else self._other(row["parent_id"]).input_value(rest)
        if rest and (head in ("ancestors", "in_flight") or head in self.project.config.creating_facts()):
            if head == "ancestors":
                related = self.ancestors()
            elif head == "in_flight":
                related = self.in_flight()
            else:
                related = [c["id"] for c in self.db.children(self.id) if c["via"] == head]
            out = []
            for other_id in related:
                other = self._other(other_id)
                value = other.input_value(rest)
                if value not in (None, "", []):
                    out.append({"id": other_id, "item": other.row["title"] or other.row["request"], rest: value})
            return out
        if name == "impact":
            return effective_impact(row)
        if name in ("request", "title", "kind", "state"):
            return row[name]
        return self.db.facts(self.id).get(name)

    def _other(self, item_id: int) -> ItemContext:
        return ItemContext(self.db, self.project, item_id)
