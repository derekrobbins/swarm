"""The state machine: requirements as named checks on an item's facts, and routing.

The state machine never calls a model: the same facts always produce the same transition
(ADR 0002). A requirement entry is one of:

    check_name                 a check that takes no argument
    {check_name: argument}     a check that takes one
    {not: entry}               passes when entry fails
    {any: [[entry, ...], ...]} passes when every entry of at least one group passes

A module may supply checks; they are named "<module>.<check>".
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from swarm.errors import ConfigError
from swarm.modules.contracts import CheckedItem


@dataclass
class Related:
    """A child or blocker as requirements see it."""

    state: str
    via: str | None = None  # what related it: the fact that created the child, or made the blocker


@dataclass
class ItemView:
    """What requirements may look at: an item's recorded facts and its relations."""

    id: int
    number: int
    kind: str | None
    state: str
    impact: int | None
    parent_id: int | None
    parent_number: int | None
    origin: str | None
    depth: int
    facts: dict[str, Any] = field(default_factory=dict)
    children: list[Related] = field(default_factory=list)
    blockers: list[Related] = field(default_factory=list)
    visits: dict[str, int] = field(default_factory=dict)  # entries into each state since the item last started afresh

    def as_data(self) -> CheckedItem:
        return {
            "number": self.number, "kind": self.kind, "state": self.state, "impact": self.impact,
            "parent_number": self.parent_number, "origin": self.origin, "depth": self.depth, "facts": self.facts,
            "children": [{"state": c.state, "via": c.via} for c in self.children],
            "blockers": [{"state": b.state, "via": b.via} for b in self.blockers],
        }

    def fact(self, path: str) -> Any:
        """A fact's value, or a value inside it with a dotted path (`verification.passed`)."""
        name, *keys = path.split(".")
        value = self.facts.get(name)
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        return value

    def children_via(self, via: str | None) -> list[Related]:
        return [c for c in self.children if via is None or c.via == via]

    def blockers_via(self, via: str | None) -> list[Related]:
        return [b for b in self.blockers if via is None or b.via == via]


def _as_list(arg: Any) -> list[Any]:
    return arg if isinstance(arg, list) else [arg]


def _empty(v: Any) -> bool:
    return v is None or v == [] or v == "" or v == {}


def _states_and_via(arg: Any) -> tuple[list[str], str | None]:
    if isinstance(arg, dict):
        return _as_list(arg.get("states", [])), arg.get("via")
    return _as_list(arg), None


def _children_in(i: ItemView, arg: Any) -> bool:
    states, via = _states_and_via(arg)
    return all(c.state in states for c in i.children_via(via))


def _blockers_in(i: ItemView, arg: Any) -> bool:
    states, via = _states_and_via(arg)
    return all(b.state in states for b in i.blockers_via(via))


_NO_ARG: dict[str, Callable[[ItemView], bool]] = {
    "has_kind": lambda i: i.kind is not None,
    "no_kind": lambda i: i.kind is None,
    "has_origin": lambda i: i.origin is not None,
    "top_level": lambda i: i.parent_id is None,
    "has_parent": lambda i: i.parent_id is not None,
}

# Checks that may be written bare or with an argument: the fact whose value created the
# children (`{has_children: questions}`); bare, any child counts.
_OPTIONAL_ARG: dict[str, Callable[[ItemView, Any], bool]] = {
    "has_children": lambda i, via: bool(i.children_via(via)),
    "no_children": lambda i, via: not i.children_via(via),
}

_WITH_ARG: dict[str, Callable[[ItemView, Any], bool]] = {
    "kind_is": lambda i, a: i.kind in _as_list(a),
    "kind_not": lambda i, a: i.kind not in _as_list(a),
    "has_fact": lambda i, a: i.fact(a) is not None and (not _empty(i.fact(a)) or i.fact(a) is False),
    "no_fact": lambda i, a: i.fact(a) is None,
    "fact_true": lambda i, a: i.fact(a) is True,
    "fact_false": lambda i, a: i.fact(a) is False,
    "fact_empty": lambda i, a: _empty(i.fact(a)),
    "fact_not_empty": lambda i, a: not _empty(i.fact(a)),
    "facts_equal": lambda i, a: i.fact(a[0]) is not None and i.fact(a[0]) == i.fact(a[1]),
    # A fact holds this value: {fact_is: [fact, value]}.
    "fact_is": lambda i, a: i.fact(a[0]) is not None and i.fact(a[0]) == a[1],
    # The item has entered the state fewer than `count` times: {visits_below: {state: s, count: n}}.
    "visits_below": lambda i, a: i.visits.get(a["state"], 0) < a["count"],
    "completed": lambda i, a: i.facts.get(f"completed:{a}") is True,
    "origin_is": lambda i, a: i.origin == a,
    # Every child (optionally only those a fact created) is in one of these states.
    "children_in": _children_in,
    # Every blocker (optionally only those a fact made) is in one of these states.
    "blockers_in": _blockers_in,
}

CHECK_NAMES = sorted([*_NO_ARG, *_OPTIONAL_ARG, *_WITH_ARG])

ModuleCheck = Callable[[CheckedItem, Any], bool]


def validate_requirements(entries: list[Any], where: str, module_checks: dict[str, ModuleCheck] | None = None) -> None:
    for entry in entries:
        _validate_entry(entry, where, module_checks)


def _validate_entry(entry: Any, where: str, module_checks: dict[str, ModuleCheck] | None) -> None:
    if isinstance(entry, str):
        if entry in _NO_ARG or entry in _OPTIONAL_ARG:
            return
        if entry in _WITH_ARG:
            raise ConfigError(f"{where}: check {entry!r} needs an argument, as {{{entry}: ...}}")
        _validate_module_check(entry, where, module_checks)
        return
    if isinstance(entry, dict) and len(entry) == 1:
        (name, arg), = entry.items()
        if name == "not":
            _validate_entry(arg, where, module_checks)
            return
        if name == "any":
            if not isinstance(arg, list) or not arg or not all(isinstance(g, list) and g for g in arg):
                raise ConfigError(f"{where}: 'any' takes a list of non-empty lists of requirements")
            for group in arg:
                for e in group:
                    _validate_entry(e, where, module_checks)
            return
        if name == "facts_equal" and not (isinstance(arg, list) and len(arg) == 2):
            raise ConfigError(f"{where}: facts_equal takes two fact names, as {{facts_equal: [a, b]}}")
        if name == "fact_is" and not (isinstance(arg, list) and len(arg) == 2 and isinstance(arg[0], str)):
            raise ConfigError(f"{where}: fact_is takes a fact name and a value, as {{fact_is: [fact, value]}}")
        if name == "visits_below" and not (
            isinstance(arg, dict) and set(arg) == {"state", "count"} and isinstance(arg["state"], str)
            and isinstance(arg["count"], int) and not isinstance(arg["count"], bool)
        ):
            raise ConfigError(f"{where}: visits_below takes a state and a count, as {{visits_below: {{state: s, count: n}}}}")
        if name in _WITH_ARG or name in _OPTIONAL_ARG:
            return
        if name in _NO_ARG:
            raise ConfigError(f"{where}: check {name!r} takes no argument")
        _validate_module_check(name, where, module_checks)
        return
    raise ConfigError(f"{where}: cannot read requirement {entry!r}")


def _validate_module_check(name: str, where: str, module_checks: dict[str, ModuleCheck] | None) -> None:
    if "." not in name:
        raise ConfigError(f"{where}: unknown check {name!r}; known checks: {', '.join(CHECK_NAMES)}")
    if module_checks is not None and name not in module_checks:
        raise ConfigError(f"{where}: no loaded module supplies check {name!r}")


def passes(entries: list[Any], item: ItemView, module_checks: dict[str, ModuleCheck] | None = None) -> bool:
    return all(_passes(e, item, module_checks or {}) for e in entries)


def _passes(entry: Any, item: ItemView, module_checks: dict[str, ModuleCheck]) -> bool:
    if isinstance(entry, str):
        if entry in _NO_ARG:
            return _NO_ARG[entry](item)
        if entry in _OPTIONAL_ARG:
            return _OPTIONAL_ARG[entry](item, None)
        return bool(module_checks[entry](item.as_data(), None))
    (name, arg), = entry.items()
    if name == "not":
        return not _passes(arg, item, module_checks)
    if name == "any":
        return any(all(_passes(e, item, module_checks) for e in group) for group in arg)
    if name in _WITH_ARG:
        return _WITH_ARG[name](item, arg)
    if name in _OPTIONAL_ARG:
        return _OPTIONAL_ARG[name](item, arg)
    return bool(module_checks[name](item.as_data(), arg))


@dataclass
class Route:
    target: str | None
    tried: list[str]


def route(states: dict[str, Any], item: ItemView, from_state: str, module_checks: dict[str, ModuleCheck] | None = None) -> Route:
    """The first state after from_state, in configured order, whose requirements pass."""
    tried: list[str] = []
    for target in states[from_state].next:
        name = item.origin if target == "origin" else target
        if name is None or name not in states:
            tried.append(f"{target} (no origin recorded)")
            continue
        if passes(states[name].requires, item, module_checks):
            return Route(target=name, tried=tried)
        tried.append(name)
    return Route(target=None, tried=tried)


def distance_to_end(states: dict[str, Any]) -> dict[str, int]:
    """How many transitions each state is from the nearest terminal state; favours items
    closest to finishing."""
    reverse: dict[str, set[str]] = {s: set() for s in states}
    for name, s in states.items():
        for t in s.next:
            if t in reverse:
                reverse[t].add(name)
    ends = [name for name, s in states.items() if s.is_terminal]
    dist = {name: 0 for name in ends}
    queue = deque(ends)
    while queue:
        cur = queue.popleft()
        for prev in reverse.get(cur, ()):
            if prev not in dist:
                dist[prev] = dist[cur] + 1
                queue.append(prev)
    far = max(dist.values(), default=0) + 1
    return {s: dist.get(s, far) for s in states}
