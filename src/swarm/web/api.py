"""What the web UI's JSON views carry: payloads over the `Swarm` facade and the activity feed.

No HTTP lives here. Each builder reads the feed before the status, so a payload is at least as
new as its `seq`, and raises `LookupError` for a project or item that does not exist.
"""

from __future__ import annotations

from typing import Any

from swarm.app import Swarm, removal_notice
from swarm.errors import SwarmError
from swarm.items import item_ref
from swarm.web.feed import Feed


def attention(projects: list[dict[str, Any]]) -> int:
    """How many things wait for the operator: items needing attention, and unreadable projects."""
    return sum(1 for p in projects if p["error"]) + sum(1 for p in projects for i in p["items"] if i["attention"])


def home(swarm: Swarm, feed: Feed) -> dict[str, Any]:
    seq, lines = feed.since()
    statuses = swarm.status()
    projects = []
    for status in statuses:
        try:
            projects.append({**status, "machine": swarm.machine(status["project"])})
        except SwarmError:
            continue  # removed since `status` listed it
    return {"seq": seq, "lines": lines, "attention": attention(statuses), "projects": projects}


def _project(swarm: Swarm, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        (status,) = swarm.status(name)
        return status, {**status, "machine": swarm.machine(name)}
    except SwarmError as e:
        raise LookupError(str(e)) from e


def project(swarm: Swarm, feed: Feed, name: str) -> dict[str, Any]:
    seq, _ = feed.since()
    status, view = _project(swarm, name)
    return {"seq": seq, "attention": attention(swarm.status()), "project": view,
            "removal_notice": removal_notice(name, len(status["items"]), status["folder"], delete_folder=False)}


def item(swarm: Swarm, feed: Feed, name: str, number: int) -> dict[str, Any]:
    seq, _ = feed.since()
    status, view = _project(swarm, name)
    entry = next((i for i in status["items"] if i["number"] == number), None)
    if entry is None:
        raise LookupError(f"no item #{number} in {name}")
    try:
        history = swarm.history(item_ref(name, number))
    except SwarmError as e:
        raise LookupError(str(e)) from e
    return {"seq": seq, "attention": attention(swarm.status()), "project": view, "entry": entry, "history": history}


def poll(swarm: Swarm, feed: Feed, after: int | None) -> dict[str, Any]:
    seq, lines = feed.since(after)
    return {"seq": seq, "lines": lines, "attention": attention(swarm.status())}
