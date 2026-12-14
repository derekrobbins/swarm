"""The swarm command."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from swarm.app import Swarm
from swarm.config import BUILTIN_COMMANDS, CommandDef, load_config
from swarm.errors import SwarmError
from swarm.init import Included, diff, init, open_in_editor
from swarm.items import item_ref
from swarm.paths import default_paths


ITEM_HELP = "<project>#<number>, or just the number inside the project's folder"


def _configured_commands() -> tuple[dict[str, CommandDef], str | None]:
    """The commands the central configuration defines, and why there are none if it is missing
    or broken. Only init and module-test run without one, so nothing that goes wrong loading it
    may stop them: init is how a broken configuration is repaired."""
    try:
        return load_config(default_paths().config_file).commands, None
    except SwarmError as e:
        return {}, str(e)
    except Exception as e:  # a configuration malformed in a way not yet refused by name
        return {}, f"could not load the configuration: {type(e).__name__}: {e}"


def _parser(commands: dict[str, CommandDef]) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="swarm", description="Manage agentic workers through a software development workflow.")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="copy the included configuration into the central configuration directory and open it")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--force", action="store_true", help="replace the included files already copied; keep any others")
    g.add_argument("--diff", action="store_true", help="show what the installed included configuration changes in your copy")

    s = sub.add_parser("new", help="create and register a project")
    s.add_argument("name")

    s = sub.add_parser("remove", help="unregister a project and delete everything Swarm keeps for it")
    s.add_argument("name", metavar="project")
    s.add_argument("--delete-folder", action="store_true", help="also delete the project's folder")
    s.add_argument("--yes", action="store_true", help="do not ask for confirmation")

    for name, c in commands.items():
        s = sub.add_parser(name, help=c.help or None)
        s.set_defaults(configured=True)
        if c.create is not None:
            s.add_argument("target", metavar="project")
            s.add_argument("text")
        else:
            s.add_argument("target", metavar="item", help=ITEM_HELP)
        if c.set is not None:
            s.add_argument("value", nargs="?", help="yes or no, when the answer is yes or no")
            g = s.add_mutually_exclusive_group()
            g.add_argument("--option", type=int, help="the number of the option you choose")
            g.add_argument("--text", help="your own words")

    s = sub.add_parser("run", help="start the orchestrator for every registered project")
    s.add_argument("--until-idle", action="store_true", help="stop when there is nothing left to pick up")

    s = sub.add_parser("status", help="show items, claims, stalls and what is waiting for you")
    s.add_argument("project", nargs="?")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("history", help="show an item's facts, worker runs and transitions")
    s.add_argument("item", help=ITEM_HELP)
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("retry", help="clear a stalled item so it is tried again")
    s.add_argument("item", help=ITEM_HELP)

    s = sub.add_parser("impact", help="override an item's impact")
    s.add_argument("item", help=ITEM_HELP)
    s.add_argument("impact", type=int)

    s = sub.add_parser("module-test", help="run a module's own tests and the contract suites for its types")
    s.add_argument("path")
    s.add_argument("pytest_args", nargs=argparse.REMAINDER)
    return p


def _print_status(projects: list[dict[str, Any]]) -> None:
    if not projects:
        print("No projects. Create one with: swarm new <name>")
    for p in projects:
        print(f"{p['project']}  ({p['folder']})")
        if p["error"]:
            print(f"  configuration cannot be read: {p['error']}")
        if not p["items"]:
            print("  no items")
        for i in p["items"]:
            marks = []
            if i["claimed"]:
                marks.append("claimed")
            marks.extend(i["marks"])
            if i["stalled"]:
                marks.append(f"STALLED: {i['stalled_reason']}")
            indent = "    " if i["parent_number"] else "  "
            impact = i["impact"] if i["impact"] is not None else "-"
            kind = i["kind"] or "-"
            print(f"{indent}#{i['number']} [{i['state']}] {i['title']}  ({kind}, impact {impact})" + (f"  {'; '.join(marks)}" if marks else ""))
            awaiting = i["awaiting"]
            if awaiting:
                print(f"{indent}  ? waiting for you: {i['request']}")
                for n, choice in enumerate(awaiting["choices"] or [], 1):
                    print(f"{indent}      {n}. {choice}")
                for fact, value in awaiting["shows"].items():
                    print(f"{indent}    {fact}: {value}")
                how = "yes | no" if awaiting["yes_no"] else ("--option N | --text \"...\"" if awaiting["choices"] else "--text \"...\"")
                print(f"{indent}    reply with: swarm {awaiting['command']} {item_ref(p['project'], i['number'])} {how}")
            attention = i["attention"]
            if attention and attention["why"] == "state":
                print(f"{indent}  ! needs you: {attention['text']}")
                for fact, value in attention["shows"].items():
                    print(f"{indent}    {fact}: {value}")


def _print_history(h: dict[str, Any]) -> None:
    item = h["item"]
    print(f"{item_ref(item['project'], item['number'])} [{item['state']}] {item['title'] or item['request']}")
    for e in h["events"]:
        if e["type"] == "transition":
            print(f"  {e['at']}  {e['from'] or '-'} -> {e['to']}  ({e['detail']})")
        elif e["type"] == "run":
            where = f" on {e['server']}" if e["server"] else ""
            print(f"  {e['at']}  {e['runs_on']} {e['skill']} attempt {e['attempt']}{where}: {e['outcome']}" + (f" - {e['error']}" if e["error"] else ""))
        else:
            print(f"  {e['at']}  {e['type']}: {e['detail']}")


def _confirm_remove(swarm: Swarm, name: str, delete_folder: bool) -> bool:
    """Whether the operator, told what removing the project deletes, types its name."""
    project = swarm.status(name)[0]
    fate = "delete" if delete_folder else "keep"
    print(f"This deletes project {name}, its {len(project['items'])} items and their history,"
          f" and will {fate} its folder {project['folder']}.")
    try:
        return input(f"Type {name} to confirm: ").strip() == name
    except EOFError:
        print()
        return False


def _parse_unlisted(argv: list[str]) -> argparse.Namespace:
    """A command the central configuration does not list may still be defined by a project."""
    p = argparse.ArgumentParser(prog=f"swarm {argv[0]}", description="a command a project's configuration defines")
    p.add_argument("target", metavar="project-or-item")
    p.add_argument("words", nargs="?")
    p.add_argument("--option", type=int)
    p.add_argument("--text")
    args = p.parse_args(argv[1:])
    return argparse.Namespace(command=argv[0], configured=True, target=args.target,
                              text=args.text or args.words, option=args.option)


def _init(args: argparse.Namespace, included: Included | None) -> int:
    paths = default_paths()
    try:
        print(diff(paths, included) if args.diff else init(paths, included, force=args.force, open_editor=open_in_editor))
    except SwarmError as e:
        print(f"swarm: {e}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None, included: Included | None = None) -> int:
    """The swarm command. `included` is the configuration `swarm init` copies, when whatever
    launched Swarm has one."""
    argv = sys.argv[1:] if argv is None else argv
    commands, config_error = _configured_commands()
    listed = {*commands, *BUILTIN_COMMANDS}
    if argv and not argv[0].startswith("-") and argv[0] not in listed:
        args = _parse_unlisted(argv)
    else:
        args = _parser(commands).parse_args(argv)
    if args.command == "init":
        return _init(args, included)
    if args.command == "module-test":
        from swarm.modules.testing import run_module_tests

        return run_module_tests(args.path, args.pytest_args)
    if config_error:
        print(f"swarm: {config_error}", file=sys.stderr)
        return 1
    swarm: Swarm | None = None
    try:
        swarm = Swarm()
        if getattr(args, "configured", False):
            text = getattr(args, "text", None) or getattr(args, "value", None)
            _print_command(swarm.command(args.command, args.target, text, getattr(args, "option", None)))
            return 0
        match args.command:
            case "new":
                r = swarm.new_project(args.name)
                print(f"Created project {r['name']} in {r['folder']}")
            case "remove":
                if not args.yes and not _confirm_remove(swarm, args.name, args.delete_folder):
                    print("swarm: nothing removed", file=sys.stderr)
                    return 1
                r = swarm.remove_project(args.name, delete_folder=args.delete_folder)
                print(f"Removed project {r['name']}; {'deleted' if r['folder_deleted'] else 'kept'} {r['folder']}.")
            case "run":
                swarm.run(until_idle=args.until_idle)
            case "status":
                data = swarm.status(args.project)
                print(json.dumps(data, indent=1)) if args.json else _print_status(data)
            case "history":
                h = swarm.history(args.item)
                print(json.dumps(h, indent=1, default=str)) if args.json else _print_history(h)
            case "retry":
                print(f"Item {swarm.retry(args.item)} will be tried again.")
            case "impact":
                print(f"Item {swarm.set_impact(args.item, args.impact)} now has impact {args.impact}.")
    except SwarmError as e:
        print(f"swarm: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        if swarm is not None:
            swarm.close()
    return 0


def _print_command(r: dict[str, Any]) -> None:
    if "created" in r:
        print(f"Created item {r['created']}")
    elif "set" in r:
        print(f"Set {r['set']} on item {r['item']}.")
    elif r["moved"]:
        print(f"Moved {', '.join(r['moved'])} to {r['state']}.")
    else:
        print("Nothing to move.")


if __name__ == "__main__":
    sys.exit(main())
