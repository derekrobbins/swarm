"""Swarm's own actions, which a state may run as steps alongside skills.

Each action is told its step's `with:` settings. It says which skill its first worker runs
(so the orchestrator can reserve a model server before picking the item up), checks its
settings before anything runs, and when run says whether the item rests or carries on.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol

from swarm.config import ACTIONS
from swarm.errors import ConfigError, Stall
from swarm.items import item_label
from swarm.machine import route
from swarm.modules.contracts import CODE_HOSTING
from swarm.project import ProjectContext
from swarm.skills import Skill

if TYPE_CHECKING:
    from swarm.engine import Transition


class Outcome(Enum):
    CONTINUE = "continue"  # go on to the state's next step
    REST = "rest"  # stop here; pick the item up again later


class Action(Protocol):
    def first_skill(self, settings: dict[str, Any]) -> str | None: ...

    def validate(self, project: ProjectContext, state: str, settings: dict[str, Any]) -> None: ...

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome: ...


class _NoWorker:
    def first_skill(self, settings: dict[str, Any]) -> str | None:
        return None

    def validate(self, project: ProjectContext, state: str, settings: dict[str, Any]) -> None:
        pass


class Operator(_NoWorker):
    """Rest until the operator answers. Must be its state's only step."""

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        return Outcome.REST


class Wait(_NoWorker):
    """Rest until a next state's requirements pass, e.g. once every child is done."""

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        project = t.project
        routed = route(project.config.states, t.item.view(), t.state, project.checks)
        return Outcome.REST if routed.target is None else Outcome.CONTINUE


def _field_of(skill: Skill, field_type: str) -> str:
    names = skill.fields_of_type(field_type)
    if not names:
        raise Stall(f"skill {skill.name!r} must have a result field of type {field_type!r} for this action")
    return names[0]


class Resolve:
    """Settle open questions without the operator where blind answers agree with the
    recommendation; leave the rest, and every consequential question, for the operator."""

    SKILLS = (("consequential", "boolean"), ("blind", "text"), ("match", "option"))

    def first_skill(self, settings: dict[str, Any]) -> str | None:
        return settings.get("consequential")

    def validate(self, project: ProjectContext, state: str, settings: dict[str, Any]) -> None:
        for slot, field_type in self.SKILLS:
            name = settings.get(slot)
            if not name:
                raise ConfigError(f"state {state!r}: the resolve action needs `with: {{{slot}: <skill>}}`")
            if name not in project.skills:
                raise ConfigError(f"state {state!r} uses skill {name!r}, which does not exist")
            if not project.skills[name].fields_of_type(field_type):
                raise ConfigError(f"state {state!r}: skill {name!r} needs a result field of type {field_type!r}")

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        try:
            judge, blind, match = (t.project.skill(settings[slot]) for slot, _ in self.SKILLS)
        except KeyError as e:
            raise Stall(f"the resolve action needs a {e.args[0]!r} skill in `with`") from e
        judge_field = _field_of(judge, "boolean")
        judge_reason = next(iter(judge.fields_of_type("text")), None)
        answer_field = _field_of(blind, "text")
        option_field = _field_of(match, "option")
        count = t.project.config.resolution.blind_answers
        db = t.db
        for q in db.questions(t.item.id, "open"):
            if q["consequential"] or q["blind_answers"]:
                continue  # already judged; waiting for the operator
            options = q["options"]
            verdict = t.run_worker(judge, {
                "question": q["text"], "options": options,
                "recommended": options[q["recommended"]], "tradeoffs": q["tradeoffs"],
            })
            consequential = bool(getattr(verdict, judge_field))
            db.update_question(
                q["id"], consequential=int(consequential),
                consequential_reason=getattr(verdict, judge_reason) if judge_reason else None,
            )
            if consequential:
                continue
            answers = []
            for _ in range(count):
                # The blind worker sees the question and the codebase, never the options or the
                # recommendation; the matcher sees the options but not the recommendation.
                answer = getattr(t.run_worker(blind, {"question": q["text"]}), answer_field)
                picked = getattr(t.run_worker(match, {"question": q["text"], "options": options, "blind_answer": answer}), option_field)
                if picked is not None and not 0 <= picked < len(options):
                    picked = None
                answers.append({"answer": answer, "option": picked})
            db.update_question(q["id"], blind_answers=answers)
            if all(a["option"] == q["recommended"] for a in answers):
                db.settle_question(q["id"], options[q["recommended"]], q["recommended"], "resolution")
        return Outcome.CONTINUE


class Merge(_NoWorker):
    """Merge a leaf's branch into its integration branch; a top-level item then waits for the
    operator to merge its integration branch into main (through a pull request if Code
    Hosting is configured). Swarm never merges into main."""

    def run(self, t: Transition, settings: dict[str, Any]) -> Outcome:
        db, item, copies = t.db, t.item, t.working_copies
        vc, repo = t.project.vc, t.project.repo_path
        row = item.row
        integ = copies.ensure_integration_branch()
        facts = db.facts(item.id)
        is_leaf = not db.children(item.id)
        if is_leaf and not facts.get("merged"):
            leaf = copies.leaf
            if not vc.branch_exists(repo, leaf):
                raise Stall(f"there is no branch {leaf} to merge")
            result = vc.merge(repo, leaf, integ, str(copies.scratch_path("merge")),
                              f"Merge item {item.id}: {item_label(row, 60)}")
            # Either way the leaf branch goes: after a conflict, implementation starts afresh,
            # told what conflicted.
            vc.delete_branch(repo, leaf)
            if not result["merged"]:
                db.set_fact(item.id, "merge_conflict", result["conflicts"])
                db.set_fact(item.id, "verification", None)
                return Outcome.CONTINUE
            db.set_fact(item.id, "merge_conflict", None)
            db.set_fact(item.id, "merged", True)
        if row["parent_id"] is not None:
            return Outcome.CONTINUE
        hosting = t.project.modules.get(CODE_HOSTING)
        if hosting is not None:
            pr = facts.get("pull_request")
            hosting.push(repo, integ)
            if not pr:
                pr = hosting.open_pull_request(repo, integ, t.project.main_branch, item_label(row, 72), self.pull_request_body(t))
                db.set_fact(item.id, "pull_request", pr)
            merged = hosting.is_merged(repo, str(pr["id"]))
        else:
            merged = vc.is_merged(repo, integ, t.project.main_branch)
        if not merged:
            return Outcome.REST
        db.set_fact(item.id, "merged_to_main", True)
        return Outcome.CONTINUE

    @staticmethod
    def pull_request_body(t: Transition) -> str:
        row = t.item.row
        lines = [row["request"], "", f"Swarm item {t.item.id}."]
        children = t.db.children(t.item.id)
        if children:
            lines += ["", "Made of:"] + [f"- {item_label(c)}" for c in children]
        return "\n".join(lines)


REGISTRY: dict[str, Action] = {"resolve": Resolve(), "operator": Operator(), "wait": Wait(), "merge": Merge()}
assert set(REGISTRY) == set(ACTIONS), "every action named in configuration has an implementation"
