"""One item as the engine and the commands see it: its view for requirements, the inputs a
worker gets, and routing it to its next state."""

from __future__ import annotations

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
            blockers=[Related(b["state"]) for b in db.blockers(self.id)],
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
        """An item property or fact; `parent.x`, `ancestors.x`, or `<fact>.x` for each child
        that fact created."""
        row = self.row
        head, _, rest = name.partition(".")
        if rest and head == "parent":
            return None if row["parent_id"] is None else self._other(row["parent_id"]).input_value(rest)
        if rest and (head == "ancestors" or head in self.project.config.creating_facts()):
            related = self.ancestors() if head == "ancestors" else [
                c["id"] for c in self.db.children(self.id) if c["via"] == head
            ]
            out = []
            for other_id in related:
                other = self._other(other_id)
                value = other.input_value(rest)
                if value not in (None, "", []):
                    out.append({"item": other.row["title"] or other.row["request"], rest: value})
            return out
        if name == "impact":
            return effective_impact(row)
        if name in ("request", "title", "kind", "state"):
            return row[name]
        return self.db.facts(self.id).get(name)

    def _other(self, item_id: int) -> ItemContext:
        return ItemContext(self.db, self.project, item_id)
