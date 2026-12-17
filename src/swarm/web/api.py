"""What the web UI's JSON views carry: payloads over the `Swarm` facade and the activity feed.

No HTTP lives here. Each builder reads the feed before the status, so a payload is at least as
new as its `seq`, and raises `LookupError` for a project or item that does not exist.
`run_command` runs the command a `POST` names.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote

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


# Commands: each acts on the project or item its path names, and nothing else.

_PROJECT_COMMAND = re.compile(r"/api/p/([^/]+)/(remove|command/[^/]+)")
_ITEM_COMMAND = re.compile(r"/api/p/([^/]+)/([0-9]{1,9})/(retry|impact|command/[^/]+)")


def run_command(swarm: Swarm, path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Run the command a `POST` to `path` names, with its JSON body. Raises `SwarmError` when
    Swarm refuses it, `LookupError` when the path names no command or no project, and
    `ValueError` when a field of the body is of the wrong type."""
    if path == "/api/projects":
        name = _text(body, "name").strip()
        swarm.new_project(name)
        return {"ok": True, "name": name}
    m = _PROJECT_COMMAND.fullmatch(path) or _ITEM_COMMAND.fullmatch(path)
    if m is None:
        raise LookupError(path)
    project = unquote(m[1])
    try:
        swarm.project_row(project)
    except SwarmError as e:
        raise LookupError(str(e)) from e
    if m.re is _PROJECT_COMMAND:
        if m[2] == "remove":
            _remove(swarm, project, body)
            return {"ok": True}
        command = unquote(m[2].removeprefix("command/"))
        text = _text(body, "text")
        return {"ok": True, "created": swarm.command(command, project, text=text or None)["created"]}
    ref, action = item_ref(project, int(m[2])), m[3]
    if action == "retry":
        swarm.retry(ref)
    elif action == "impact":
        impact = _integer(body, "impact")
        if impact is None:
            raise ValueError("impact must be a whole number")
        swarm.set_impact(ref, impact)
    else:
        _item_command(swarm, unquote(action.removeprefix("command/")), ref, body)
    return {"ok": True}


def _item_command(swarm: Swarm, command: str, ref: str, body: dict[str, Any]) -> None:
    """A `set` or `move` command: the operator's own words if there are any, else the option."""
    text, option = _text(body, "text"), _integer(body, "option")
    if text.strip():
        result = swarm.command(command, ref, text=text)
    elif option is not None:
        result = swarm.command(command, ref, option=option)
    else:
        result = swarm.command(command, ref)
    if result.get("moved") == []:
        raise SwarmError(f"item {ref} has finished; {command} moved nothing")


def _remove(swarm: Swarm, project: str, body: dict[str, Any]) -> None:
    delete_folder = body.get("delete_folder", False)
    if not isinstance(delete_folder, bool):
        raise ValueError("delete_folder must be true or false")
    if _text(body, "confirm") != project:
        raise SwarmError(f"Type {project} to confirm; nothing was removed")
    (status,) = swarm.status(project)
    held = [f"#{i['number']}" for i in status["items"] if i["claimed"]]
    if held:
        raise SwarmError(
            f"Workers are on {', '.join(held)}. Remove {project} here once they finish, "
            f"or stop swarm run and use: swarm remove {project}"
        )
    swarm.remove_project(project, delete_folder=delete_folder)


def _text(body: dict[str, Any], name: str) -> str:
    """A text field, "" when absent."""
    value = body.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    return value


def _integer(body: dict[str, Any], name: str) -> int | None:
    """A whole-number field, None when absent."""
    value = body.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")
    return value
