"""Items: one item as requirements and workers see it, and the item lifecycle, which makes
every change to where an item rests and carries out what that sets off."""

from __future__ import annotations

import time
from typing import Any

import yaml

from swarm.db import Db
from swarm.facts import fact_type
from swarm.machine import ItemView, Related, route
from swarm.modules.contracts import ISSUE_TRACKING, PROJECT_MANAGEMENT, MirroredItem
from swarm.project import ProjectContext


def effective_impact(row: Any) -> int | None:
    """The operator's impact if they set one, else the worker's."""
    return row["impact_override"] or row["impact"]


def item_ref(project: str, number: int) -> str:
    """How the operator names an item: its project and its item number, as `app#3`."""
    return f"{project}#{number}"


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

    @property
    def number(self) -> int:
        """The item number: what workers, the operator and other software know the item by."""
        return self.row["number"]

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

    def top_number(self) -> int:
        """The item number of the top-level item this item belongs to."""
        return self._other(self.top_id()).number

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
        return fact is not None and fact_type(fact).raises_questions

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
            number=row["number"],
            kind=row["kind"],
            state=row["state"],
            impact=effective_impact(row),
            parent_id=row["parent_id"],
            parent_number=None if row["parent_id"] is None else self._other(row["parent_id"]).number,
            origin=row["origin"],
            depth=row["depth"],
            facts=db.facts(self.id),
            children=[Related(c["state"], c["via"]) for c in db.children(self.id)],
            blockers=[Related(b["state"], b["blocker_via"]) for b in db.blockers(self.id)],
            visits=db.visit_counts(self.id),
        )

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
                    out.append({"number": other.number, "item": other.row["title"] or other.row["request"], rest: value})
            return out
        if name == "impact":
            return effective_impact(row)
        if name in ("request", "title", "kind", "state"):
            return row[name]
        return self.db.facts(self.id).get(name)

    def _other(self, item_id: int) -> ItemContext:
        return ItemContext(self.db, self.project, item_id)


class Lifecycle:
    """Every change to where an item rests, and what that sets off: who is woken, what is
    cleared, and the mirror outward. Nothing else writes an item's state, stall, rest or
    visit count.

    `project` is None when its configuration cannot be read; items can still be changed, but
    not routed, and nothing is mirrored.
    """

    def __init__(self, db: Db, project: ProjectContext | None):
        self.db = db
        self.project = project

    # Creating

    def create(self, project_id: int, request: str, state: str, *, kind: str | None = None, title: str | None = None,
               parent: Any = None, via: str | None = None) -> int:
        """A new item resting in `state`. A child (given its parent's row and the fact that
        created it) takes its parent's impact, and its kind unless one is given."""
        if parent is None:
            item_id = self.db.add_item(project_id, request, state, kind=kind, title=title)
        else:
            item_id = self.db.add_item(
                project_id, request, state, kind=kind or parent["kind"], title=title, impact=effective_impact(parent),
                parent_id=parent["id"], depth=parent["depth"] + 1, via=via,
            )
        self._mirror(item_id)
        return item_id

    # Moving

    def route(self, item: ItemContext, from_state: str, reason: str) -> str | None:
        """Move the item to the first next state whose requirements pass, or stall it."""
        assert self.project is not None
        db, config = self.db, self.project.config
        routed = route(config.states, item.view(), from_state, self.project.checks)
        if routed.target is None:
            tried = ", ".join(routed.tried) or "every target"
            self.stall(item.id, f"no state it may enter after {from_state!r}; requirements failed for {tried}")
            return None
        limit = config.visit_limit(routed.target)
        if db.visits(item.id, routed.target) >= limit:
            self.stall(item.id, f"visit limit reached: entered {routed.target!r} {limit} times")
            return None
        origin = from_state if config.states[routed.target].records_origin else None
        if not db.move(item.id, from_state, routed.target, reason, origin=origin):
            return None
        self._moved(item.id)
        return routed.target

    def move(self, item_id: int, state: str, reason: str) -> None:
        """Put the item in `state` whatever its requirements say, as the operator or another
        item's work may, and start it afresh there."""
        row = self.db.item(item_id)
        assert row is not None
        if row["state"] != state:
            self.db.move(item_id, row["state"], state, reason)
        self.db.start_afresh(item_id)
        self._moved(item_id)

    def _moved(self, item_id: int) -> None:
        """The item, and whatever may be waiting on it, look again."""
        row = self.db.item(item_id)
        assert row is not None
        parent = [row["parent_id"]] if row["parent_id"] is not None else []
        self.db.wake([item_id, *parent, *self.db.dependents(item_id)])
        self._mirror(item_id)

    # Resting, waking and stalling

    def rest(self, item_id: int, seconds: float, since: int) -> None:
        """Leave the item alone for a while, unless it was woken after it counted `since`
        wakes: whoever decides to rest read the item before deciding, and a change made
        meanwhile must not be slept through."""
        self.db.rest(item_id, time.time() + max(seconds, 0.001), since)

    def wake(self, item_id: int) -> None:
        self.db.wake([item_id])

    def stall(self, item_id: int, reason: str) -> None:
        self.db.stall(item_id, reason)
        self._mirror(item_id)

    def start_afresh(self, item_id: int) -> None:
        """Clear the item's stall and its visit counts, and wake it."""
        self.db.start_afresh(item_id)
        self._mirror(item_id)

    # What the item is

    def describe(self, item_id: int, *, kind: str | None = None, title: str | None = None, impact: int | None = None) -> None:
        self.db.describe(item_id, kind=kind, title=title, impact=impact)
        self._mirror(item_id)

    def override_impact(self, item_id: int, impact: int) -> None:
        self.db.override_impact(item_id, impact)
        self._mirror(item_id)

    def _number(self, item_id: int) -> int:
        row = self.db.item(item_id)
        assert row is not None
        return row["number"]

    # Mirroring

    def _mirror(self, item_id: int) -> None:
        """Mirror the item outward. Mirroring is a convenience: a failure never affects the item."""
        project, item = self.project, self.db.item(item_id)
        if project is None or item is None:
            return
        states = project.config.states
        data: MirroredItem = {
            "number": item["number"], "project": project.row["name"], "title": item_label(item),
            "request": item["request"], "kind": item["kind"], "impact": effective_impact(item),
            "state": item["state"], "stalled": bool(item["stalled"]), "stalled_reason": item["stalled_reason"],
            "parent_number": None if item["parent_id"] is None else self._number(item["parent_id"]),
            "finished": item["state"] in states and states[item["state"]].is_terminal,
        }
        for module_type in (ISSUE_TRACKING, PROJECT_MANAGEMENT):
            if not project.modules.has(module_type):
                continue
            try:
                ext = self.db.mirror_id(item_id, module_type)
                if module_type == ISSUE_TRACKING:
                    tracker = project.modules.get(ISSUE_TRACKING)
                    assert tracker is not None
                    out = tracker.mirror_issue(project.repository_path, data, ext)
                else:
                    board = project.modules.get(PROJECT_MANAGEMENT)
                    assert board is not None
                    out = board.mirror_card(project.repository_path, data, list(states), ext)
                self.db.set_mirror_id(item_id, module_type, str(out["external_id"]))
            except Exception as e:
                self.db.add_event(item_id, "mirror_failed", f"{module_type}: {type(e).__name__}: {e}")
