"""Swarm's own actions, which a state may run as steps alongside skills.

None is tied to a particular state, skill or fact: an action is told, in its step's `with:`
settings, the names of the facts it reads and writes. Before anything runs it checks those
settings against the facts table; when run it says whether the item carries on or rests.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol

from swarm.config import ACTIONS, Config
from swarm.errors import ConfigError, Stall
from swarm.facts import Piece, create_children
from swarm.items import ItemContext, item_label, item_ref
from swarm.machine import route
from swarm.modules.contracts import CODE_HOSTING, VERSION_CONTROL

if TYPE_CHECKING:
    from swarm.engine import Transition


class Outcome(Enum):
    CONTINUE = "continue"  # go on to the state's next step
    REST = "rest"  # stop here; pick the item up again later


class Action(Protocol):
    needs: tuple[str, ...]  # the module types it cannot run without

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None: ...

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome: ...


def _fact_settings(config: Config, where: str, settings: dict[str, Any], required: tuple[str, ...],
                   optional: tuple[str, ...] = ()) -> None:
    """Settings that each name a fact in the facts table."""
    unknown = sorted(set(settings) - set(required) - set(optional))
    if unknown:
        raise ConfigError(f"{where}: unknown settings {', '.join(unknown)}; expected {', '.join(required + optional)}")
    for key in required:
        if key not in settings:
            raise ConfigError(f"{where}: needs `with: {{{key}: <fact>}}`")
    for key, fact in settings.items():
        if fact not in config.facts:
            raise ConfigError(f"{where}: {key} names fact {fact!r}, which is not in the facts table")


class Wait:
    """Rest until one of the state's next states may be entered."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ())

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        project = t.project
        routed = route(project.config.states, t.item.view(), t.state, project.checks)
        return Outcome.REST if routed.target is None else Outcome.CONTINUE


class SetFacts:
    """Set facts: `with: {name: value}`, where `{fact: other}` copies another fact and
    null clears one."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        if not settings:
            raise ConfigError(f"{where}: name the facts to set in `with`")
        for name, value in settings.items():
            if name not in config.facts:
                raise ConfigError(f"{where}: sets fact {name!r}, which is not in the facts table")
            if isinstance(value, dict) and set(value) == {"fact"} and value["fact"] not in config.facts:
                raise ConfigError(f"{where}: copies fact {value['fact']!r}, which is not in the facts table")

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        facts = t.db.facts(t.item.id)
        for name, value in settings.items():
            if isinstance(value, dict) and set(value) == {"fact"}:
                value = facts.get(value["fact"])
            t.db.set_fact(t.item.id, name, value)
        return Outcome.CONTINUE


class RecordChange:
    """Record the item's branch against its integration branch: `{paths, diff}`."""

    needs: tuple[str, ...] = (VERSION_CONTROL,)

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ("fact",))

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        t.db.set_fact(t.item.id, settings["fact"], t.working_copies.change())
        return Outcome.CONTINUE


class Verify:
    """Run the project's verification command on the item's branch: `{passed, exit_code, output}`."""

    needs: tuple[str, ...] = (VERSION_CONTROL,)

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ("fact",))

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        t.db.set_fact(t.item.id, settings["fact"], t.working_copies.verify_branch())
        return Outcome.CONTINUE


class MergeBranch:
    """Merge the item's branch into its integration branch, then delete it. On a conflict,
    record the conflicting paths in `conflicts`; otherwise clear them and set `merged`."""

    needs: tuple[str, ...] = (VERSION_CONTROL,)

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ("merged", "conflicts"))

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        copies, vc, repository = t.working_copies, t.project.vc, t.project.repository_path
        with copies.integration_lock():  # a sibling may be merging into the same branch
            integ, leaf = copies.ensure_integration_branch(), copies.leaf
            if not vc.branch_exists(repository, leaf):
                raise Stall(f"there is no branch {leaf} to merge")
            result = vc.merge(repository, leaf, integ, str(copies.scratch_path("merge")), f"Merge item {t.item.number}: {item_label(t.item.row, 60)}")
            vc.delete_branch(repository, leaf)
        if result["merged"]:
            t.db.set_fact(t.item.id, settings["conflicts"], None)
            t.db.set_fact(t.item.id, settings["merged"], True)
        else:
            t.db.set_fact(t.item.id, settings["conflicts"], result["conflicts"])
        return Outcome.CONTINUE


class Publish:
    """Push the item's integration branch and open a pull request for it, recorded in
    `pull_request`, if Code Hosting is configured. Without it, there is nothing to do."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ("pull_request",))

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        hosting = t.project.modules.get(CODE_HOSTING)
        if hosting is None:
            return Outcome.CONTINUE
        repository, integ = t.project.repository_path, t.working_copies.ensure_integration_branch()
        hosting.push(repository, integ)
        if not t.db.facts(t.item.id).get(settings["pull_request"]):
            pr = hosting.open_pull_request(repository, integ, t.project.main_branch, item_label(t.item.row, 72), _pull_request_body(t))
            t.db.set_fact(t.item.id, settings["pull_request"], pr)
        return Outcome.CONTINUE


class AwaitMerge:
    """Rest until the operator merges the item's integration branch into main, then set
    `merged`. Swarm never merges into main. With a `pull_request` fact recorded, Code
    Hosting says whether it is merged; otherwise Version Control does."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        _fact_settings(config, where, settings, ("merged",), ("pull_request",))

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        repository, integ = t.project.repository_path, t.working_copies.integration
        pr = t.db.facts(t.item.id).get(settings["pull_request"]) if "pull_request" in settings else None
        hosting = t.project.modules.get(CODE_HOSTING)
        if pr and hosting is not None:
            merged = hosting.is_merged(repository, str(pr["id"]))
        else:
            merged = t.project.vc.is_merged(repository, integ, t.project.main_branch)
        if not merged:
            return Outcome.REST
        t.db.set_fact(t.item.id, settings["merged"], True)
        return Outcome.CONTINUE


def _typed_fact(config: Config, where: str, settings: dict[str, Any], key: str, fact_type: str) -> None:
    if config.facts[settings[key]].type != fact_type:
        raise ConfigError(f"{where}: {key} must name a fact of type {fact_type}, not {settings[key]!r}")


class SendBack:
    """Send back the work of every item the `items` fact names: each unfinished item in
    that item's top-level tree, questions aside, goes to `state` with this item as its
    blocker, and starts afresh: its visit counts cleared and the optional `facts` set (null
    clears one). The blocker records the `items` fact, so requirements can tell it apart
    (`blockers_in: {via: ..., states: [...]}`)."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        unknown = sorted(set(settings) - {"items", "state", "facts"})
        if unknown or "items" not in settings or "state" not in settings:
            raise ConfigError(f"{where}: takes `with: {{items: <fact>, state: <state>, facts: {{...}}}}`")
        _fact_settings(config, where, {"items": settings["items"]}, ("items",))
        _typed_fact(config, where, settings, "items", "items")
        if settings["state"] not in config.states:
            raise ConfigError(f"{where}: sends items to {settings['state']!r}, which is not a state")
        for name in settings.get("facts") or {}:
            if name not in config.facts:
                raise ConfigError(f"{where}: sets fact {name!r}, which is not in the facts table")

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        db, via, target, facts = t.db, settings["items"], settings["state"], settings.get("facts") or {}
        project_id = t.project.row["id"]
        named = [row["id"] for n in db.facts(t.item.id).get(via) or [] if (row := db.item_by_number(project_id, n)) is not None]
        tops = dict.fromkeys(ItemContext(db, t.project, i).top_id() for i in named)
        for top in tops:
            for item_id in ItemContext(db, t.project, top).tree():
                other = ItemContext(db, t.project, item_id)
                if other.is_finished() or other.is_question():
                    continue
                db.add_blocker(item_id, t.item.id, via)
                for name, value in facts.items():
                    db.set_fact(item_id, name, value)
                t.items.move(item_id, target, f"sent back by {item_ref(t.project.row['name'], t.item.number)}")
        return Outcome.CONTINUE


class CreateChildren:
    """Create one child per entry of the fact `from`, through the children fact `via` (so
    they enter its `creates` state, after any drafted files it carries first), of the
    optional `kind` (otherwise as `via` creates them). `from` is a text list, each entry a
    child's request, or pieces, each a child's title and request with the facts it carries."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        facts = {k: v for k, v in settings.items() if k != "kind"}
        _fact_settings(config, where, facts, ("from", "via"))
        if config.facts[settings["from"]].type not in ("text_list", "pieces"):
            raise ConfigError(f"{where}: from must name a fact of type text_list or pieces, not {settings['from']!r}")
        _typed_fact(config, where, settings, "via", "children")
        if "kind" in settings and settings["kind"] not in config.kinds:
            raise ConfigError(f"{where}: kind {settings['kind']!r} is not in kinds")

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        entries = t.db.facts(t.item.id).get(settings["from"]) or []
        if entries:
            create_children(t.recording(), settings["via"], [_piece(e) for e in entries], settings.get("kind"))
        return Outcome.CONTINUE


def _piece(entry: Any) -> Piece:
    """A child to create from one entry of a text list or of pieces."""
    if isinstance(entry, str):
        return Piece(None, entry)
    facts = {k: v for k, v in entry.items() if k not in ("title", "description")}
    return Piece(entry["title"], entry["description"], facts=facts)


class Note:
    """Add `text` to the item's history, as an event of its own."""

    needs: tuple[str, ...] = ()

    def validate(self, config: Config, where: str, settings: dict[str, Any]) -> None:
        if set(settings) != {"text"} or not isinstance(settings["text"], str) or not settings["text"].strip():
            raise ConfigError(f"{where}: note takes `with: {{text: <words>}}`")

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        t.db.add_event(t.item.id, "note", settings["text"])
        return Outcome.CONTINUE


def _pull_request_body(t: Transition) -> str:
    row = t.item.row
    lines = [row["request"], "", f"Swarm item {t.item.number}."]
    children = t.db.children(t.item.id)
    if children:
        lines += ["", "Made of:"] + [f"- {item_label(c)}" for c in children]
    return "\n".join(lines)


REGISTRY: dict[str, Action] = {
    "wait": Wait(), "set_facts": SetFacts(), "record_change": RecordChange(), "verify": Verify(),
    "merge_branch": MergeBranch(), "publish": Publish(), "await_merge": AwaitMerge(),
    "send_back": SendBack(), "create_children": CreateChildren(), "note": Note(),
}
assert set(REGISTRY) == set(ACTIONS), "every action named in configuration has an implementation"
