"""One item as the engine and the commands see it: its view for requirements, the inputs a
worker gets, and routing it to its next state."""

from __future__ import annotations

from typing import Any

import yaml

from swarm.db import Db
from swarm.machine import ItemView, route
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
        open_qs = db.questions(self.id, "open")
        done = self.project.config.done_state
        return ItemView(
            id=self.id,
            kind=row["kind"],
            state=row["state"],
            impact=effective_impact(row),
            parent_id=row["parent_id"],
            origin=row["origin"],
            depth=row["depth"],
            facts=db.facts(self.id),
            open_questions=len(open_qs),
            consequential_questions=sum(1 for q in open_qs if q["consequential"]),
            settled_questions=len(db.questions(self.id, "settled")),
            children_done=[c["state"] == done for c in db.children(self.id)],
            blockers_done=[b["state"] == done for b in db.blockers(self.id)],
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

    def render_inputs(self, names: list[str], extras: dict[str, Any]) -> str:
        """Only the facts a skill declares, so a small context window is not spent on history."""
        parts: list[str] = []
        for name in names:
            value = self.input_value(name, extras)
            if value is None or value == [] or value == "":
                continue
            text = value if isinstance(value, str) else yaml.safe_dump(value, sort_keys=False, allow_unicode=True).strip()
            parts.append(f"## {name}\n\n{text}")
        return "\n\n".join(parts) if parts else "(no inputs)"

    def input_value(self, name: str, extras: dict[str, Any]) -> Any:
        if name in extras:
            return extras[name]
        if name.startswith("parent."):
            parent = self.row["parent_id"]
            return None if parent is None else self._other(parent).input_value(name[len("parent."):], {})
        if name.startswith("ancestors."):
            sub = name[len("ancestors."):]
            out = []
            for ancestor_id in self.ancestors():
                ancestor = self._other(ancestor_id)
                value = ancestor.input_value(sub, {})
                if value not in (None, "", []):
                    out.append({"item": ancestor.row["title"] or ancestor.row["request"], sub: value})
            return out
        db, row = self.db, self.row
        match name:
            case "request" | "title" | "kind":
                return row[name]
            case "impact":
                return effective_impact(row)
            case "questions":
                return [{"question": q["text"], "answer": q["answer"]} for q in db.questions(self.id, "settled")]
            case "open_questions":
                return [q["text"] for q in db.questions(self.id, "open")]
            case "findings":
                return [{"claim": f["claim"], "source": f["source"], "quote": f["quote"]} for f in db.findings(self.id)]
            case "children":
                return [{"title": c["title"] or c["request"], "state": c["state"]} for c in db.children(self.id)]
        return db.facts(self.id).get(name)

    def _other(self, item_id: int) -> ItemContext:
        return ItemContext(self.db, self.project, item_id)
