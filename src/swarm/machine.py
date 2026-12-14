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


@dataclass
class ItemView:
    """What requirements may look at: an item's recorded facts and its relations."""

    id: int
    kind: str | None
    state: str
    impact: int | None
    parent_id: int | None
    origin: str | None
    depth: int
    facts: dict[str, Any] = field(default_factory=dict)
    open_questions: int = 0
    consequential_questions: int = 0
    settled_questions: int = 0
    children_done: list[bool] = field(default_factory=list)
    blockers_done: list[bool] = field(default_factory=list)

    def as_data(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "state": self.state, "impact": self.impact,
            "parent_id": self.parent_id, "origin": self.origin, "depth": self.depth,
            "facts": self.facts, "open_questions": self.open_questions,
            "consequential_questions": self.consequential_questions,
            "settled_questions": self.settled_questions,
            "children_done": self.children_done, "blockers_done": self.blockers_done,
        }


def _as_list(arg: Any) -> list[Any]:
    return arg if isinstance(arg, list) else [arg]


def _empty(v: Any) -> bool:
    return v is None or v == [] or v == "" or v == {}


def _truthy_fact(v: Any) -> bool:
    if isinstance(v, dict) and "passed" in v:
        return bool(v["passed"])
    return v is True


_NO_ARG: dict[str, Callable[[ItemView], bool]] = {
    "has_kind": lambda i: i.kind is not None,
    "no_kind": lambda i: i.kind is None,
    "open_questions": lambda i: i.open_questions > 0,
    "no_open_questions": lambda i: i.open_questions == 0,
    "consequential_questions": lambda i: i.consequential_questions > 0,
    "settled_questions": lambda i: i.settled_questions > 0,
    "has_children": lambda i: bool(i.children_done),
    "no_children": lambda i: not i.children_done,
    "all_children_done": lambda i: bool(i.children_done) and all(i.children_done),
    "undone_blockers": lambda i: not all(i.blockers_done),
    "no_undone_blockers": lambda i: all(i.blockers_done),
    # Facts Swarm itself records: verification after a change, and the merge action's outcome.
    "verification_passed": lambda i: _truthy_fact(i.facts.get("verification")),
    "verification_failed": lambda i: i.facts.get("verification") is not None and not _truthy_fact(i.facts.get("verification")),
    "merged": lambda i: i.facts.get("merged") is True,
    "merged_to_main": lambda i: i.facts.get("merged_to_main") is True,
    "merge_conflict": lambda i: not _empty(i.facts.get("merge_conflict")),
    "has_origin": lambda i: i.origin is not None,
    "top_level": lambda i: i.parent_id is None,
    "has_parent": lambda i: i.parent_id is not None,
    "rejected": lambda i: i.facts.get("rejected") is True,
    "not_rejected": lambda i: i.facts.get("rejected") is not True,
}

_WITH_ARG: dict[str, Callable[[ItemView, Any], bool]] = {
    "kind_is": lambda i, a: i.kind in _as_list(a),
    "kind_not": lambda i, a: i.kind not in _as_list(a),
    "has_fact": lambda i, a: not _empty(i.facts.get(a)) or i.facts.get(a) is False,
    "no_fact": lambda i, a: i.facts.get(a) is None,
    "fact_true": lambda i, a: _truthy_fact(i.facts.get(a)),
    "fact_false": lambda i, a: a in i.facts and not _truthy_fact(i.facts.get(a)),
    "fact_empty": lambda i, a: _empty(i.facts.get(a)),
    "fact_not_empty": lambda i, a: not _empty(i.facts.get(a)),
    "completed": lambda i, a: i.facts.get(f"completed:{a}") is True,
    "origin_is": lambda i, a: i.origin == a,
}

CHECK_NAMES = sorted([*_NO_ARG, *_WITH_ARG])

ModuleCheck = Callable[[dict[str, Any], Any], bool]


def validate_requirements(entries: list[Any], where: str, module_checks: dict[str, ModuleCheck] | None = None) -> None:
    for entry in entries:
        _validate_entry(entry, where, module_checks)


def _validate_entry(entry: Any, where: str, module_checks: dict[str, ModuleCheck] | None) -> None:
    if isinstance(entry, str):
        if entry in _NO_ARG:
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
        if name in _WITH_ARG:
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
        return bool(module_checks[entry](item.as_data(), None))
    (name, arg), = entry.items()
    if name == "not":
        return not _passes(arg, item, module_checks)
    if name == "any":
        return any(all(_passes(e, item, module_checks) for e in group) for group in arg)
    if name in _WITH_ARG:
        return _WITH_ARG[name](item, arg)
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


def distance_to_done(states: dict[str, Any], done_state: str) -> dict[str, int]:
    """How many transitions each state is from the done state; favours items closest to done."""
    reverse: dict[str, set[str]] = {s: set() for s in states}
    for name, s in states.items():
        for t in s.next:
            if t in reverse:
                reverse[t].add(name)
    dist = {done_state: 0}
    queue = deque([done_state])
    while queue:
        cur = queue.popleft()
        for prev in reverse.get(cur, ()):
            if prev not in dist:
                dist[prev] = dist[cur] + 1
                queue.append(prev)
    far = max(dist.values(), default=0) + 1
    return {s: dist.get(s, far) for s in states}
