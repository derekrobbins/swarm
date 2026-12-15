"""The web UI's pages: Swarm's views turned into HTML, with no I/O.

Every value passes through `_e`, so text a model wrote that looks like markup is shown as
typed and never runs. Nothing here names a state, fact, skill or command: it shows
whatever the views hold. Nothing here writes a `style` attribute or a script either, since
the server's content security policy refuses both: every look comes from a class.

Each job has one piece of markup, drawn by one function, on every page: a chip, a field, a
card, the card of an item that needs the operator. `static/app.css` styles them.
"""

from __future__ import annotations

import html
import json
import zlib
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import quote

from swarm.app import removal_notice
from swarm.items import item_ref

_LABELS = 8          # the label colours `static/app.css` has, `label-0` upwards
_TERMINAL_SHOWN = 5  # the items a terminal state's list shows, newest first


def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _project_url(name: str) -> str:
    return f"/p/{quote(name, safe='')}"


def _item_url(project: str, number: int) -> str:
    return f"{_project_url(project)}/{number}"


# Chips: the small labels an item carries, in one order wherever it is shown.

def _chip(text: Any, kind: str) -> str:
    return f'<span class="chip {kind}">{_e(text)}</span>'


def _label(kind: str, machine: dict[str, Any]) -> str:
    """The label colour of a kind: by its place among the machine's kinds, so that the kinds
    of one machine differ while the colours last; a kind the machine lacks, by its name. Either
    way one kind has one colour on every page."""
    kinds = machine["kinds"]
    place = kinds.index(kind) if kind in kinds else zlib.crc32(kind.encode("utf-8"))
    return f"label-{place % _LABELS}"


def _flags(i: dict[str, Any]) -> list[str]:
    """Whether the item needs the operator, and whether a worker is on it."""
    chips = []
    if i["stalled"]:
        chips.append(_chip("stalled", "stalled"))
    elif i["attention"] is not None:
        chips.append(_chip("needs you", "attention"))
    if i["claimed"]:
        chips.append(_chip("under way", "under-way"))
    return chips


def _kind(i: dict[str, Any], machine: dict[str, Any]) -> list[str]:
    return [] if i["kind"] is None else [_chip(i["kind"], f"kind {_label(i['kind'], machine)}")]


def _extras(i: dict[str, Any]) -> list[str]:
    """The impact as a meter of five, then the marks."""
    chips = []
    if i["impact"] is not None:
        n = i["impact"]
        segments = "".join(f'<i class="seg{" on" if k <= n else ""}"></i>' for k in range(1, 6))
        said = f"impact {_e(n)} of 5"
        chips.append(f'<span class="impact" title="{said}"><span class="sr">{said}</span>{segments}</span>')
    return chips + [_chip(mark, "mark") for mark in i["marks"]]


def _chips(i: dict[str, Any], machine: dict[str, Any]) -> str:
    return " ".join(_flags(i) + _kind(i, machine) + [_chip(i["state"], "state")] + _extras(i))


# Values, fields and forms.

def _name(fact: str) -> str:
    """A fact's name as a label: its `_` as spaces."""
    return fact.replace("_", " ")


def _value(value: Any) -> str:
    """A fact's value: one line as it is, several lines or structured data in `<pre>`, and
    an empty list or map as the word."""
    if isinstance(value, str):
        return f"<pre>{_e(value)}</pre>" if "\n" in value else _e(value)
    if value is None or isinstance(value, (bool, int, float)):
        return _e(json.dumps(value))
    if not value:
        return '<span class="muted">empty</span>'
    return f"<pre>{_e(json.dumps(value, indent=1, ensure_ascii=False))}</pre>"


def _facts(shows: dict[str, Any]) -> str:
    if not shows:
        return ""
    rows = "".join(f'<dt title="{_e(name)}">{_e(_name(name))}</dt><dd>{_value(value)}</dd>' for name, value in shows.items())
    return f'<dl class="kv">{rows}</dl>'


def _form(action: str, next: str, inner: str, attrs: str = "") -> str:
    """A form that posts to `action` and carries the page it is on, so the answer comes back there."""
    return (
        f'<form method="post" action="{_e(action)}"{attrs}>'
        f'{inner}<input type="hidden" name="next" value="{_e(next)}"></form>'
    )


def _field(label: str, control: str) -> str:
    return f'<label class="field"><span class="label">{_e(label)}</span>{control}</label>'


def _empty(text: str) -> str:
    return f'<p class="empty">{_e(text)}</p>'


def _begins(text: str, start: str) -> bool:
    """Whether `text` begins with `start`, however either is spaced."""
    return " ".join(text.split()).startswith(" ".join(start.split()))


# What the operator can do to one item.

def _moves(project: str, entry: dict[str, Any], machine: dict[str, Any], next: str) -> list[str]:
    """A button for each command that moves the item; none once it is finished."""
    if entry["finished"]:
        return []
    base = _item_url(project, entry["number"])
    return [
        _form(f"{base}/command/{quote(c['name'], safe='')}", next, f'<button title="{_e(c["help"])}">{_e(c["name"])}</button>')
        for c in machine["commands"] if c["effect"] == "move"
    ]


def _answer(project: str, entry: dict[str, Any], machine: dict[str, Any], next: str,
            shows: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """The form that answers what the item waits for, the buttons that send it, and the
    shown facts left to list. The buttons stand apart from the form, beside the item's
    other buttons, and name it. A shown fact whose value is exactly one of the choices is
    written on that choice, under the fact's own name, and not listed again. No choice is
    marked: the operator chooses."""
    awaiting = entry["awaiting"]
    help_text = ""
    for c in machine["commands"]:
        if c["name"] == awaiting["command"]:
            help_text = c["help"]
    form_id = f"f-{project}-{entry['number']}"
    action = f"{_item_url(project, entry['number'])}/command/{quote(awaiting['command'], safe='')}"
    attrs = f' id="{_e(form_id)}" class="answer"'
    named = f' form="{_e(form_id)}" title="{_e(help_text)}"'
    if awaiting["yes_no"]:
        buttons = f'<button name="text" value="yes"{named}>yes</button> <button name="text" value="no"{named}>no</button>'
        return _form(action, next, "", attrs), buttons, shows
    choices = awaiting["choices"] or []
    said: dict[int, list[str]] = {}
    listed: dict[str, Any] = {}
    for name, value in shows.items():
        at = [n for n, choice in enumerate(choices) if choice == value]
        if len(at) == 1:
            said.setdefault(at[0], []).append(name)
        else:
            listed[name] = value
    rows = "".join(
        f'<label class="choice"><input type="radio" name="option" value="{n + 1}"> <span class="choice-text lines">{_e(choice)}</span>'
        f'{"".join(" " + _chip(_name(name), "mark") for name in said.get(n, []))}</label>'
        for n, choice in enumerate(choices)
    )
    text = _field("Or answer in your own words" if choices else "Your answer",
                  f'<textarea name="text" rows="{2 if choices else 3}" placeholder="{_e(help_text)}"></textarea>')
    inner = (f'<div class="choices">{rows}</div>' if choices else "") + text
    button = f'<button class="primary" form="{_e(form_id)}">{_e(awaiting["command"])}</button>'
    return _form(action, next, inner, attrs), button, listed


def _needs(project: str, entry: dict[str, Any], machine: dict[str, Any], next: str, card_id: str, head: bool) -> str:
    """The card of an item that needs the operator: what it waits for, what bears on it, and
    the form or buttons that move it on. With `head` it names the item, for a page of many;
    without, it is the item's own page, which has named it already."""
    attention = entry["attention"]
    awaiting = entry["awaiting"]
    stalled = entry["stalled"]
    base = _item_url(project, entry["number"])
    parts: list[str] = []
    if head:
        parts.append(
            f'<header class="card-head"><a class="ref" href="{_e(base)}">{_e(item_ref(project, entry["number"]))}</a> '
            f"{_chips(entry, machine)}</header>"
        )
        # The request is shown whole below; a title that only begins it would say it twice.
        if not (awaiting and _begins(entry["request"], entry["title"])):
            parts.append(f'<h3 class="card-title">{_e(entry["title"])}</h3>')
    if awaiting:
        parts.append(f'<p class="request lines">{_e(entry["request"])}</p>')
    if stalled:
        parts.append(f'<pre class="reason">{_e(attention["text"] or "")}</pre>')
    elif attention["why"] == "state" and attention["text"]:
        parts.append(f'<p class="instruction lines">{_e(attention["text"])}</p>')
    shows = attention["shows"] or (awaiting["shows"] if awaiting else {})
    form = buttons = ""
    if awaiting:
        form, buttons, shows = _answer(project, entry, machine, next, shows)
    parts.append(_facts(shows))
    parts.append(form)
    if stalled:
        retry = "<button>retry</button>" if awaiting else '<button class="primary">retry</button>'
        buttons = f"{buttons} {_form(f'{base}/retry', next, retry)}".strip()
    moves = " ".join(_moves(project, entry, machine, next))
    if buttons or moves:
        parts.append(f'<div class="actions">{buttons}<span class="spacer"></span>{moves}</div>')
    kind = "stalled" if stalled else "attention"
    return f'<article class="card needs {kind}" id="{_e(card_id)}">{"".join(parts)}</article>'


# The document.

def layout(title: str, body: str, attention: int, error: str | None = None, seq: int | None = None,
           crumbs: Iterable[tuple[str, str]] = (), page: str = "") -> str:
    """The whole document around a page's body. The title and the app bar count what needs
    attention; `crumbs` are the labels and addresses that lead to this page, the last its
    own; `page` is a class for the kind of page. `seq` is the newest activity line the page
    was rendered after, which the script starts from. Such a page also has a notice, hidden,
    where the script says when the page cannot update, and a word in the app bar for it."""
    data = "" if seq is None else f' data-seq="{seq}"'
    notice = "" if seq is None else '<p id="notice" hidden></p>\n'
    live = "" if seq is None else '<span id="live" class="live">live</span>\n'
    shown = f"({attention}) {title}" if attention > 0 else title
    error_html = f'<p id="error">{_e(error)}</p>\n' if error is not None else ""
    if not body and error is not None:
        # A refusal with no page to show it on: the reason, and the way back.
        error_html = f'<div class="card lone">\n{error_html}<p><a href="/">Go to the home page</a></p>\n</div>'
    trail = list(crumbs)
    current = ' aria-current="page"'
    links = " ".join(
        f'<a href="{_e(url)}"{current if n == len(trail) - 1 else ""}>{_e(label)}</a>'
        for n, (label, url) in enumerate(trail)
    )
    body_class = f' class="page-{_e(page)}"' if page else ""
    count = f"{attention} {'needs' if attention == 1 else 'need'} you"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(shown)}</title>\n"
        '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">\n'
        '<link rel="stylesheet" href="/static/app.css">\n'
        '<script src="/static/app.js" defer></script>\n'
        "</head>\n"
        f"<body{body_class}>\n"
        '<header class="appbar">\n'
        '<a class="brand" href="/"><img src="/static/favicon.svg" alt="" width="20" height="20"> Swarm</a>\n'
        f'<nav id="crumbs" aria-label="Breadcrumb">{links}</nav>\n'
        f'<a id="attention-count"{"" if attention > 0 else " hidden"} class="chip attention" href="/#attention">{count}</a>\n'
        f"{live}"
        "</header>\n"
        f"{notice}<main{data}>\n"
        f"{error_html}{body}\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def sign_in() -> str:
    """The token form, the only page open without the session."""
    token = '<input type="password" name="token" value="" autocomplete="current-password" autofocus>'
    return (
        '<div class="card lone">\n<h1>Sign in</h1>\n'
        '<form method="post" action="/sign-in">\n'
        f'{_field("Token", token)}\n'
        '<button class="primary">Sign in</button>\n'
        "</form>\n</div>"
    )


# Home.

def _counts(items: list[dict[str, Any]]) -> tuple[int, int, int]:
    """How many items are under way, resting and finished."""
    finished = sum(1 for i in items if i["finished"])
    under_way = sum(1 for i in items if i["claimed"] and not i["finished"])
    return under_way, len(items) - finished - under_way, finished


def home(projects: list[dict[str, Any]], machines: dict[str, dict[str, Any]], lines: list[str]) -> str:
    """What needs attention across every project, then each project with its counts, with
    the activity beside them."""
    needs: list[str] = []
    for p in projects:
        name = p["project"]
        if p["error"]:
            needs.append(
                f'<article class="card needs stalled unreadable"><header class="card-head">'
                f'<a class="ref" href="{_e(_project_url(name))}">{_e(name)}</a> {_chip("cannot be read", "stalled")}</header>'
                f'<p class="instruction">Swarm is skipping this project until its configuration can be read.</p>'
                f'<pre class="reason">{_e(p["error"])}</pre></article>'
            )
        needs += [
            _needs(name, i, machines[name], "/", f"att-{name}-{i['number']}", head=True)
            for i in p["items"] if i["attention"] is not None
        ]
    attention_html = "\n".join(needs) if needs else _empty("Nothing needs you.")
    count = f' <span class="count">{len(needs)}</span>' if needs else ""

    tiles: list[str] = []
    for p in projects:
        name = p["project"]
        waiting = sum(1 for i in p["items"] if i["attention"] is not None)
        chip = " " + _chip(f"{waiting} {'needs' if waiting == 1 else 'need'} you", "attention") if waiting else ""
        figures = "".join(
            f'<div class="figure"><b>{n}</b> <span>{label}</span></div>'
            for n, label in zip(_counts(p["items"]), ("under way", "resting", "finished"))
        )
        tiles.append(
            f'<article class="card project" id="project-{_e(name)}">'
            f'<h3><a href="{_e(_project_url(name))}">{_e(name)}</a>{chip}</h3>'
            f'<div class="figures">{figures}</div></article>'
        )
    create = _form("/projects", "/", _field("New project", '<input type="text" name="name" value="" autocomplete="off">')
                   + "<button>create</button>", ' class="card project new"')
    none = "" if tiles else _empty("No projects yet. Name one here, or use: swarm new <name>")
    activity = "".join(f"<li>{_e(line)}</li>" for line in lines)
    return (
        '<h1 class="sr">Swarm</h1>\n<div class="home">\n<div class="home-main">\n'
        f'<section id="attention">\n<h2>Needs you{count}</h2>\n{attention_html}\n</section>\n'
        f'<section id="projects">\n<h2>Projects</h2>\n{none}<div class="tiles">\n{"".join(tiles)}\n{create}\n</div>\n</section>\n'
        "</div>\n"
        f'<section class="card home-side"><h2>Activity</h2><ol id="activity">{activity}</ol>'
        f'<p class="empty">Nothing yet. Lines appear here while Swarm works.</p></section>\n'
        "</div>"
    )


# A project, as a tree and as a board.

def _project_head(project: dict[str, Any], board: bool, extra: str = "") -> str:
    """A project's name, its counts, and the control that switches its two views."""
    name = project["project"]
    base = _project_url(name)
    under_way, resting, finished = _counts(project["items"])
    current = ' aria-current="page"'
    return (
        f'<header id="project-head" class="page-head">\n<h1>{_e(name)}</h1>\n'
        f'<p class="summary">{under_way} under way · {resting} resting · {finished} finished</p>\n'
        f'<nav id="views" class="segmented" aria-label="View">'
        f'<a href="{_e(base)}"{"" if board else current}>Tree</a> '
        f'<a href="{_e(base + "?view=board")}"{current if board else ""}>Board</a></nav>\n'
        f"{extra}</header>\n"
    )


def _composer(project: dict[str, Any], machine: dict[str, Any], next: str) -> str:
    """One form for every command that creates an item: what to create, then a button for
    each command, which names its own address."""
    base = _project_url(project["project"])
    creates = [c for c in machine["commands"] if c["effect"] == "create"]
    if not creates:
        return ""
    first, *others = [f"{base}/command/{quote(c['name'], safe='')}" for c in creates]
    buttons = f'<button class="primary" title="{_e(creates[0]["help"])}">{_e(creates[0]["name"])}</button>' + "".join(
        f' <button formaction="{_e(action)}" title="{_e(c["help"])}">{_e(c["name"])}</button>'
        for action, c in zip(others, creates[1:])
    )
    helps = " · ".join(f"<b>{_e(c['name'])}</b>: {_e(c['help'])}" for c in creates)
    inner = (
        _field("New item", '<textarea name="text" rows="2"></textarea>')
        + f'<div class="actions">{buttons}</div><p class="help">{helps}</p>'
    )
    return f'<section id="commands" class="card composer">{_form(first, next, inner)}</section>\n'


def _settings(project: dict[str, Any], next: str) -> str:
    """What is rarely done to a project, closed until asked for: removing it, which says
    what that deletes."""
    name = project["project"]
    folder = project["folder"]
    before, found, after = removal_notice(name, len(project["items"]), folder, delete_folder=False).partition(folder)
    notice = f"{_e(before)}<code>{_e(folder)}</code>{_e(after)}" if found else _e(before)
    confirm = '<input type="text" name="confirm" value="" autocomplete="off">'
    remove = _form(
        f"{_project_url(name)}/remove", next,
        f'{_field(f"Type {name} to confirm", confirm)}'
        '<label class="check"><input type="checkbox" name="delete_folder" value="yes"> Delete its folder too</label>'
        '<button class="danger">remove project</button>',
    )
    return (
        '<details id="settings"><summary>Project settings</summary>'
        f'<section class="card danger-zone"><h2>Remove this project</h2><p>{notice}</p>{remove}</section></details>\n'
    )


def _row(project: str, i: dict[str, Any], machine: dict[str, Any]) -> str:
    """An item as one line of a list: its number, its title, then its chips."""
    url = _e(_item_url(project, i["number"]))
    reason = f'<p class="stall-reason lines">{_e(i["stalled_reason"] or "")}</p>' if i["stalled"] else ""
    return (
        f'<div class="row"><a class="num" href="{url}">#{_e(i["number"])}</a> '
        f'<a class="title" href="{url}" title="{_e(i["title"])}">{_e(i["title"])}</a> '
        f'<span class="chips">{_chips(i, machine)}</span></div>{reason}'
    )


def _branch(project: str, i: dict[str, Any], children: dict[int | None, list[dict[str, Any]]],
            machine: dict[str, Any]) -> str:
    below = children.get(i["number"], [])
    nested = f"<ul>{''.join(_branch(project, c, children, machine) for c in below)}</ul>" if below else ""
    return f'<li id="item-{_e(i["number"])}">{_row(project, i, machine)}{nested}</li>'


def project_tree(project: dict[str, Any], machine: dict[str, Any]) -> str:
    """A project's items as a tree under their parents; finished top-level items are collapsed."""
    name = project["project"]
    children: dict[int | None, list[dict[str, Any]]] = {}
    for i in project["items"]:
        children.setdefault(i["parent_number"], []).append(i)
    top = children.get(None, [])
    open_items = [i for i in top if not i["finished"]]
    done = [i for i in top if i["finished"]]
    listed = "".join(_branch(name, i, children, machine) for i in open_items)
    if not listed:
        listed = f"<li>{_empty('No open items.' if done else 'No items yet. Create one above.')}</li>"
    finished = "".join(_branch(name, i, children, machine) for i in done)
    here = _project_url(name)
    return (
        f"{_project_head(project, board=False)}{_composer(project, machine, here)}"
        f'<ul id="tree" class="tree card">{listed}</ul>\n'
        f'<details id="finished"><summary>Finished ({len(done)})</summary><ul class="tree card">{finished}</ul></details>\n'
        f"{_settings(project, here)}"
    )


def _card(project: str, i: dict[str, Any], machine: dict[str, Any]) -> str:
    """An item as a card of the board: its flags and kind, its title, which is the link to
    it, then its number, its parent and the rest. It carries no form: an item is answered
    on its own page and on the home page."""
    top = " ".join(_flags(i) + _kind(i, machine))
    labels = f'<div class="labels">{top}</div>' if top else ""
    parent = (
        f' <a class="parent" href="{_e(_item_url(project, i["parent_number"]))}">↑ #{_e(i["parent_number"])}</a>'
        if i["parent_number"] is not None else ""
    )
    kind = " stalled" if i["stalled"] else " attention" if i["attention"] is not None else ""
    return (
        f'<article class="card tile{kind}" id="item-{_e(i["number"])}">'
        f"{labels}"
        f'<a class="tile-title" href="{_e(_item_url(project, i["number"]))}">{_e(i["title"])}</a>'
        f'<div class="badges"><span class="num">#{_e(i["number"])}</span>{parent} {" ".join(_extras(i))}</div></article>'
    )


def project_board(project: dict[str, Any], machine: dict[str, Any], show_empty: bool = False) -> str:
    """A project's items as cards in one list per state, in the machine's order with its
    terminal states last; a state the machine lacks but items are in gets a list after the
    machine's own. A state with no items is left out unless `show_empty`, and then it is a
    collapsed list. A terminal state's list shows its newest few."""
    name = project["project"]
    base = f"{_project_url(name)}?view=board"
    here = base + ("&empty=show" if show_empty else "")
    columns: dict[str, bool] = {s["name"]: s["terminal"] for s in machine["states"]}
    for i in project["items"]:
        columns.setdefault(i["state"], False)
    held = {i["state"] for i in project["items"]}
    lists = []
    for state, terminal in sorted(columns.items(), key=lambda column: column[1]):    # stable: terminal last
        here_items = [i for i in project["items"] if i["state"] == state]
        if not here_items and not show_empty:
            continue
        shown = sorted(here_items, key=lambda i: -i["number"])[:_TERMINAL_SHOWN] if terminal else here_items
        more = (
            f'<a class="more" href="{_e(_project_url(name))}#finished">All {len(here_items)} in the tree</a>'
            if len(shown) < len(here_items) else ""
        )
        classes = "list" + ("" if here_items else " collapsed") + (" terminal" if terminal else "")
        lists.append(
            f'<section class="{classes}" id="col-{_e(state)}"><header class="list-head"><h2>{_e(state)}</h2> '
            f'<span class="count">{len(here_items)}</span></header>'
            f'<div class="cards">{"".join(_card(name, i, machine) for i in shown)}{more}</div></section>'
        )
    empty = len(columns) - len(held)
    toggle = ""
    if show_empty:
        toggle = f'<a class="toggle" href="{_e(base)}">Hide empty states</a>\n'
    elif empty:
        toggle = f'<a class="toggle" href="{_e(base + "&empty=show")}">Show empty states ({empty})</a>\n'
    nothing = "" if project["items"] else _empty("No items yet. Create one above.")
    return (
        f"{_project_head(project, board=True, extra=toggle)}{_composer(project, machine, here)}"
        f'<div id="board">{nothing}{"".join(lists)}</div>\n'
        f"{_settings(project, here)}"
    )


# One item.

def _time(at: str) -> str:
    """When something happened, for the script to rewrite in the browser's own time zone;
    as served, in UTC."""
    try:
        shown = datetime.fromisoformat(at).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        shown = at
    return f'<time datetime="{_e(at)}">{_e(shown)}</time>'


def _event(e: dict[str, Any]) -> str:
    at = _time(e["at"])
    if e["type"] == "transition":
        before = f"{_chip(e['from'], 'state')} " if e["from"] else ""
        return (
            f'<li class="event">{at} <div>{before}<span class="arrow">→</span> {_chip(e["to"], "state")} '
            f'<span class="detail lines">{_e(e["detail"])}</span></div></li>'
        )
    if e["type"] != "run":
        return f'<li class="event">{at} <div><span class="label">{_e(e["type"])}</span> <span class="detail lines">{_e(e["detail"])}</span></div></li>'
    result = e["result"]
    shown = [("inputs", e["inputs"]), ("result", None if result is None else json.dumps(result, indent=1, ensure_ascii=False)),
             ("error", e["error"]), ("log", e["log"])]
    inside = "".join(f"<h4>{label}</h4><pre>{_e(text)}</pre>" for label, text in shown if text)
    failed = f" {_chip('error', 'stalled')}" if e["error"] else ""
    return f'<li class="event">{at} <details><summary>{_e(e["detail"])}{failed}</summary>{inside}</details></li>'


def _finding(f: dict[str, Any]) -> str:
    dropped = "" if f["kept"] else f'<p class="muted lines">Dropped: {_e(f["reason"] or "")}</p>'
    return (
        f'<li class="finding{"" if f["kept"] else " dropped"}">{_chip(f["field"], "mark")} '
        f'<span class="claim lines">{_e(f["claim"])}</span> <span class="source">{_e(f["source"])}</span>'
        f'<blockquote class="lines">{_e(f["quote"])}</blockquote>{dropped}</li>'
    )


def _related(project: str, title: str, numbers: list[int], items: dict[int, dict[str, Any]], none: str) -> str:
    """The items a list of numbers names, each with its title and state."""
    rows = []
    for n in numbers:
        url = _e(_item_url(project, n))
        known = items.get(n)
        rest = f' <a class="title" href="{url}">{_e(known["title"])}</a> {_chip(known["state"], "state")}' if known else ""
        rows.append(f'<li><a class="num" href="{url}">#{_e(n)}</a>{rest}</li>')
    inside = f'<ul class="related">{"".join(rows)}</ul>' if rows else _empty(none)
    return f'<section class="card" id="{title.lower()}"><h2>{title}</h2>{inside}</section>\n'


def item(entry: dict[str, Any], history: dict[str, Any], machine: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """One item: its header and what it needs from the operator, then its request, facts,
    findings and history, newest first, with its details, children and blockers beside
    them. `items` are its project's, which name its parent, children and blockers."""
    project = history["item"]["project"]
    by_number = {i["number"]: i for i in items}
    here = _item_url(project, entry["number"])
    parent = by_number.get(entry["parent_number"])
    up = (
        f'<a class="parent" href="{_e(_item_url(project, parent["number"]))}">↑ #{_e(parent["number"])} {_e(parent["title"])}</a>\n'
        if parent else ""
    )
    needs = _needs(project, entry, machine, here, "needs", head=False) if entry["attention"] is not None else ""
    # The card of an item that awaits an answer shows its request whole already.
    request = "" if needs and entry["awaiting"] else (
        f'<section class="card" id="request"><h2>Request</h2><p class="lines">{_e(entry["request"])}</p></section>\n'
    )
    facts = _facts(history["facts"]) or _empty("No facts.")
    findings = "".join(_finding(f) for f in history["findings"])
    findings = f'<ul class="findings">{findings}</ul>' if findings else _empty("No findings.")
    events = "".join(_event(e) for e in reversed(history["events"]))

    # An item with no impact shows none, not the first of the five.
    impacts = ("" if entry["impact"] is not None else '<option value="">–</option>') + "".join(
        f'<option value="{n}"{" selected" if n == entry["impact"] else ""}>{n}</option>' for n in range(1, 6)
    )
    impact = _form(f"{here}/impact", here,
                   f'<label>Impact <select name="impact">{impacts}</select></label> <button>set impact</button>', ' class="inline"')
    kind = f"<dt>kind</dt><dd>{' '.join(_kind(entry, machine))}</dd>" if entry["kind"] is not None else ""
    details = f'<dl class="kv"><dt>state</dt><dd>{_chip(entry["state"], "state")}</dd>{kind}</dl>{impact}'
    moves = "" if needs else " ".join(_moves(project, entry, machine, here))
    actions = f'<section class="card" id="actions"><h2>Actions</h2><div class="actions">{moves}</div></section>\n' if moves else ""
    return (
        f'<header id="item" class="page-head">\n{up}'
        f'<h1><span class="num">#{_e(entry["number"])}</span> {_e(entry["title"])}</h1>\n'
        f'<p class="chips">{_chips(entry, machine)}</p>\n</header>\n'
        '<div class="item-layout">\n<div class="item-main">\n'
        f"{needs}\n{request}"
        f'<section class="card" id="facts"><h2>Facts</h2>{facts}</section>\n'
        f'<section class="card" id="findings"><h2>Findings</h2>{findings}</section>\n'
        f'<section class="card"><h2>History</h2><ol id="history" class="timeline">{events}</ol></section>\n'
        '</div>\n<aside class="item-side">\n'
        f'<section class="card" id="details"><h2>Details</h2>{details}</section>\n'
        f"{actions}"
        f"{_related(project, 'Children', history['children'], by_number, 'No children.')}"
        f"{_related(project, 'Blockers', history['blockers'], by_number, 'No blockers.')}"
        "</aside>\n</div>"
    )
