"""The web UI's pages: Swarm's views turned into HTML, with no I/O.

Every value passes through `_e`, so text a model wrote that looks like markup is shown as
typed and never runs. Nothing here names a state, fact, skill or command: it shows
whatever the views hold.
"""

from __future__ import annotations

import html
import json
from typing import Any
from urllib.parse import quote

from swarm.app import removal_notice
from swarm.items import item_ref


def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _project_url(name: str) -> str:
    return f"/p/{quote(name, safe='')}"


def _item_url(project: str, number: int) -> str:
    return f"{_project_url(project)}/{number}"


def _value(value: Any) -> str:
    """A fact's value: a line of text as it is, several lines or anything else in `<pre>`."""
    if isinstance(value, str):
        return f"<pre>{_e(value)}</pre>" if "\n" in value else _e(value)
    return f"<pre>{_e(json.dumps(value, indent=1, ensure_ascii=False))}</pre>"


def _para(text: str) -> str:
    """A paragraph of text, or `<pre>` when it runs to several lines."""
    return f"<pre>{_e(text)}</pre>" if "\n" in text else f"<p>{_e(text)}</p>"


def _facts(shows: dict[str, Any]) -> str:
    if not shows:
        return ""
    rows = "".join(f"<dt>{_e(name)}</dt><dd>{_value(value)}</dd>" for name, value in shows.items())
    return f"<dl>{rows}</dl>"


def _form(action: str, next: str, inner: str) -> str:
    """A form that posts to `action` and carries the page it is on, so the answer comes back there."""
    return (
        f'<form method="post" action="{_e(action)}">'
        f'<input type="hidden" name="next" value="{_e(next)}">{inner}</form>'
    )


def item_commands(project: str, entry: dict[str, Any], machine: dict[str, Any], next: str) -> str:
    """What the operator can do to one item: answer what it waits for, move it, retry it.
    Built from the item's `awaiting`, `finished` and `stalled` and the machine's commands."""
    base = _item_url(project, entry["number"])
    forms: list[str] = []
    awaiting = entry["awaiting"]
    if awaiting:
        action = f"{base}/command/{quote(awaiting['command'], safe='')}"
        label = _e(awaiting["command"])
        if awaiting["yes_no"]:
            inner = '<button name="text" value="yes">yes</button> <button name="text" value="no">no</button>'
        elif awaiting["choices"]:
            radios = "".join(
                f'<label><input type="radio" name="option" value="{n}"> {_e(choice)}</label> '
                for n, choice in enumerate(awaiting["choices"], 1)
            )
            inner = f'{radios}<textarea name="text" rows="2"></textarea> <button>{label}</button>'
        else:
            inner = f'<textarea name="text" rows="3"></textarea> <button>{label}</button>'
        forms.append(_form(action, next, inner))
    if not entry["finished"]:
        for command in machine["commands"]:
            if command["effect"] == "move":
                action = f"{base}/command/{quote(command['name'], safe='')}"
                button = f'<button title="{_e(command["help"])}">{_e(command["name"])}</button>'
                forms.append(_form(action, next, button))
    if entry["stalled"]:
        forms.append(_form(f"{base}/retry", next, "<button>retry</button>"))
    return f'<div class="commands">{"".join(forms)}</div>' if forms else ""


def _create_forms(project: dict[str, Any], machine: dict[str, Any], next: str) -> str:
    """One form per command that creates items, and the form that removes the project, which
    says what removing it deletes."""
    name = project["project"]
    base = _project_url(name)
    forms = [
        _form(
            f"{base}/command/{quote(c['name'], safe='')}", next,
            f'<textarea name="text" rows="2"></textarea> <button>{_e(c["name"])}</button> <span class="help">{_e(c["help"])}</span>',
        )
        for c in machine["commands"]
        if c["effect"] == "create"
    ]
    notice = removal_notice(name, len(project["items"]), project["folder"], delete_folder=False)
    remove = _form(
        f"{base}/remove", next,
        f"<p>{_e(notice)}</p>"
        f'<label>Type {_e(name)} to confirm <input type="text" name="confirm" value=""></label> '
        '<label><input type="checkbox" name="delete_folder" value="yes"> delete its folder too</label> '
        "<button>remove project</button>",
    )
    return f'<section id="commands">{"".join(forms)}{remove}</section>\n'


def layout(title: str, body: str, attention: int, error: str | None = None, seq: int | None = None) -> str:
    """The whole document around a page's body; the title counts what needs attention, and
    `seq` is the newest activity line the page was rendered after, which the script starts from.
    Such a page also has a notice, hidden, where the script says when the page cannot update."""
    data = "" if seq is None else f' data-seq="{seq}"'
    notice = "" if seq is None else '<p id="notice" hidden></p>\n'
    shown = f"({attention}) {title}" if attention > 0 else title
    error_html = f'<p id="error">{_e(error)}</p>\n' if error is not None else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(shown)}</title>\n"
        '<link rel="stylesheet" href="/static/app.css">\n'
        '<script src="/static/app.js" defer></script>\n'
        "</head>\n"
        "<body>\n"
        '<nav><a href="/">Swarm</a></nav>\n'
        f"{notice}<main{data}>\n"
        f"{error_html}{body}\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def home(projects: list[dict[str, Any]], machines: dict[str, dict[str, Any]], lines: list[str]) -> str:
    """What needs attention across every project, then each project with its counts."""
    needs: list[str] = []
    for p in projects:
        name = p["project"]
        if p["error"]:
            needs.append(
                f'<article class="unreadable"><h3><a href="{_e(_project_url(name))}">{_e(name)}</a></h3>'
                f"{_para('configuration cannot be read: ' + p['error'])}</article>"
            )
        for i in p["items"]:
            attention = i["attention"]
            if attention is None:
                continue
            number = i["number"]
            needs.append(
                f'<article id="att-{_e(name)}-{_e(number)}">'
                f'<h3><a href="{_e(_item_url(name, number))}">{_e(item_ref(name, number))}</a> {_e(i["title"])}</h3>'
                f'<p class="state">{_e(i["state"])}</p>'
                f"{_request(i)}"
                f"{_para(attention['text'] or '')}"
                f"{_facts(attention['shows'])}"
                f"{item_commands(name, i, machines[name], '/')}</article>"
            )
    attention_html = "\n".join(needs) if needs else "<p>Nothing needs attention.</p>"

    rows: list[str] = []
    for p in projects:
        name = p["project"]
        finished = sum(1 for i in p["items"] if i["finished"])
        under_way = sum(1 for i in p["items"] if i["claimed"] and not i["finished"])
        resting = len(p["items"]) - finished - under_way
        rows.append(
            f'<article id="project-{_e(name)}"><h3><a href="{_e(_project_url(name))}">{_e(name)}</a></h3>'
            f"<p>{under_way} under way · {resting} resting · {finished} finished</p></article>"
        )
    projects_html = "\n".join(rows) if rows else f"<p>{_e('No projects. Create one with: swarm new <name>')}</p>"

    create = _form("/projects", "/", '<label>New project <input type="text" name="name" value=""></label> <button>create</button>')
    return (
        f'<section id="attention">\n<h2>Needs attention</h2>\n{attention_html}\n</section>\n'
        f'<section id="projects">\n<h2>Projects</h2>\n{projects_html}\n{create}\n</section>\n'
        f'<section><h2>Activity</h2><ol id="activity">{"".join(f"<li>{_e(line)}</li>" for line in lines)}</ol></section>'
    )


def sign_in() -> str:
    """The token form, the only page open without the session."""
    return (
        '<form method="post" action="/sign-in">\n'
        '<label>Token <input type="password" name="token" value="" autocomplete="current-password" autofocus></label>\n'
        "<button>Sign in</button>\n"
        "</form>"
    )


def _request(i: dict[str, Any]) -> str:
    """An item's whole request where the operator answers it: its title may be cut short."""
    return _para(i["request"]) if i["awaiting"] else ""


def _row(project: str, i: dict[str, Any]) -> str:
    """What an item shows wherever it is listed: its number, title, state and what is going on."""
    parts = [
        f'<a href="{_e(_item_url(project, i["number"]))}">#{_e(i["number"])}</a>',
        f'<span class="title">{_e(i["title"])}</span>',
        f'<span class="state">{_e(i["state"])}</span>',
    ]
    if i["kind"] is not None:
        parts.append(f'<span class="kind">{_e(i["kind"])}</span>')
    if i["impact"] is not None:
        parts.append(f'<span class="impact">impact {_e(i["impact"])}</span>')
    if i["claimed"]:
        parts.append('<span class="claimed">under way</span>')
    if i["stalled"]:
        parts.append(f'<span class="stalled lines">stalled: {_e(i["stalled_reason"] or "")}</span>')
    parts += [f'<span class="mark">{_e(mark)}</span>' for mark in i["marks"]]
    if i["attention"] is not None:
        parts.append('<span class="attention">needs attention</span>')
    return " ".join(parts)


def _branch(project: str, i: dict[str, Any], children: dict[int | None, list[dict[str, Any]]]) -> str:
    below = children.get(i["number"], [])
    nested = f"<ul>{''.join(_branch(project, c, children) for c in below)}</ul>" if below else ""
    return f'<li id="item-{_e(i["number"])}">{_row(project, i)}{nested}</li>'


def _views(name: str) -> str:
    base = _project_url(name)
    return f'<nav id="views"><a href="{_e(base)}">Tree</a> <a href="{_e(base + "?view=board")}">Board</a></nav>\n'


def project_tree(project: dict[str, Any], machine: dict[str, Any]) -> str:
    """A project's items as a tree under their parents; finished top-level items are collapsed."""
    name = project["project"]
    children: dict[int | None, list[dict[str, Any]]] = {}
    for i in project["items"]:
        children.setdefault(i["parent_number"], []).append(i)
    top = children.get(None, [])
    open_items = [i for i in top if not i["finished"]]
    done = [i for i in top if i["finished"]]
    listed = "".join(_branch(name, i, children) for i in open_items)
    finished = "".join(_branch(name, i, children) for i in done)
    return (
        f"<h2>{_e(name)}</h2>\n{_views(name)}"
        f'<ul id="tree">{listed}</ul>\n'
        f'<details id="finished"><summary>Finished ({len(done)})</summary><ul>{finished}</ul></details>\n'
        f"{_create_forms(project, machine, _project_url(name))}"
    )


_TERMINAL_SHOWN = 5


def _card(project: str, i: dict[str, Any], machine: dict[str, Any], next: str) -> str:
    parent = f'<a class="parent" href="{_e(_item_url(project, i["parent_number"]))}">↑ #{_e(i["parent_number"])}</a> ' if i["parent_number"] is not None else ""
    return f'<article class="card" id="item-{_e(i["number"])}">{parent}{_row(project, i)}{_request(i)}{item_commands(project, i, machine, next)}</article>'


def project_board(project: dict[str, Any], machine: dict[str, Any]) -> str:
    """A project's items as cards in one column per state; a state the machine lacks but
    items are in gets a column after the machine's own."""
    name = project["project"]
    next = f"{_project_url(name)}?view=board"
    columns: dict[str, bool] = {s["name"]: s["terminal"] for s in machine["states"]}
    for i in project["items"]:
        columns.setdefault(i["state"], False)
    sections = []
    for state, terminal in columns.items():
        here = [i for i in project["items"] if i["state"] == state]
        shown = sorted(here, key=lambda i: -i["number"])[:_TERMINAL_SHOWN] if terminal else here
        cards = "".join(_card(name, i, machine, next) for i in shown)
        empty = "" if here else " empty"
        sections.append(
            f'<section class="column{empty}" id="col-{_e(state)}"><h3>{_e(state)} ({len(here)})</h3>{cards}</section>'
        )
    return f'<h2>{_e(name)}</h2>\n{_views(name)}<div id="board">{"".join(sections)}</div>\n{_create_forms(project, machine, next)}'


def _links(project: str, numbers: list[int]) -> str:
    return "".join(f'<li><a href="{_e(_item_url(project, n))}">#{_e(n)}</a></li>' for n in numbers)


def _event(e: dict[str, Any]) -> str:
    at = f'<time>{_e(e["at"])}</time> '
    if e["type"] == "transition":
        return f"<li class=\"lines\">{at}{_e(e['from'] or '-')} -&gt; {_e(e['to'])} ({_e(e['detail'])})</li>"
    if e["type"] != "run":
        return f"<li class=\"lines\">{at}{_e(e['type'])}: {_e(e['detail'])}</li>"
    result = e["result"]
    shown = [("inputs", e["inputs"]), ("result", None if result is None else json.dumps(result, indent=1, ensure_ascii=False)),
             ("error", e["error"]), ("log", e["log"])]
    inside = "".join(f"<h4>{label}</h4><pre>{_e(text)}</pre>" for label, text in shown if text)
    return f"<li>{at}<details><summary>{_e(e['detail'])}</summary>{inside}</details></li>"


def item(entry: dict[str, Any], history: dict[str, Any], machine: dict[str, Any]) -> str:
    """One item: its header, then its facts, findings, children, blockers and history."""
    project = history["item"]["project"]
    findings = "".join(
        f"<li class=\"lines\">{_e(f['field'])}: {_e(f['claim'])} ({_e(f['source'])}) <q>{_e(f['quote'])}</q>"
        f"{'' if f['kept'] else ' dropped: ' + _e(f['reason'] or '')}</li>"
        for f in history["findings"]
    )
    here = _item_url(project, entry["number"])
    impacts = "".join(
        f'<option value="{n}"{" selected" if n == entry["impact"] else ""}>{n}</option>' for n in range(1, 6)
    )
    impact = _form(f"{here}/impact", here, f'<label>Impact <select name="impact">{impacts}</select></label> <button>set impact</button>')
    return (
        f'<header id="item">\n<h2>{_row(project, entry)}</h2>\n{_para(entry["request"])}\n'
        f"{item_commands(project, entry, machine, here)}\n{impact}\n</header>\n"
        f'<section id="facts"><h3>Facts</h3>{_facts(history["facts"])}</section>\n'
        f'<section id="findings"><h3>Findings</h3><ul>{findings}</ul></section>\n'
        f'<section id="children"><h3>Children</h3><ul>{_links(project, history["children"])}</ul></section>\n'
        f'<section id="blockers"><h3>Blockers</h3><ul>{_links(project, history["blockers"])}</ul></section>\n'
        f'<section><h3>History</h3><ol id="history">{"".join(_event(e) for e in history["events"])}</ol></section>'
    )
