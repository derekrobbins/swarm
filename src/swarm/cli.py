"""The swarm command."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from swarm.app import Swarm
from swarm.errors import SwarmError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="swarm", description="Manage agentic workers through a software development workflow.")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("new", help="create and register a project")
    s.add_argument("name")

    s = sub.add_parser("propose", help="propose an item in plain language")
    s.add_argument("project")
    s.add_argument("text")

    s = sub.add_parser("research", help="ask a standalone research question")
    s.add_argument("project")
    s.add_argument("question")

    s = sub.add_parser("run", help="start the orchestrator for every registered project")
    s.add_argument("--until-idle", action="store_true", help="stop when there is nothing left to pick up")

    s = sub.add_parser("status", help="show items, claims, stalls and questions waiting for you")
    s.add_argument("project", nargs="?")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("history", help="show an item's facts, questions, worker runs and transitions")
    s.add_argument("item", type=int)
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("answer", help="answer a question")
    s.add_argument("question", type=int)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--option", type=int, help="the number of the option you choose")
    g.add_argument("--text", help="your own answer")

    s = sub.add_parser("retry", help="clear a stalled item so it is tried again")
    s.add_argument("item", type=int)

    s = sub.add_parser("reject", help="reject an item and its unfinished children")
    s.add_argument("item", type=int)

    s = sub.add_parser("impact", help="override an item's impact")
    s.add_argument("item", type=int)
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
        if not p["items"]:
            print("  no items")
        for i in p["items"]:
            marks = []
            if i["claimed"]:
                marks.append("claimed")
            if i["stalled"]:
                marks.append(f"STALLED: {i['stalled_reason']}")
            indent = "    " if i["parent_id"] else "  "
            impact = i["impact"] if i["impact"] is not None else "-"
            kind = i["kind"] or "-"
            print(f"{indent}#{i['id']} [{i['state']}] {i['title']}  ({kind}, impact {impact})" + (f"  {'; '.join(marks)}" if marks else ""))
            for q in i["questions"]:
                print(f"{indent}  ? question {q['id']}: {q['question']}")
                for n, opt in enumerate(q["options"], 1):
                    rec = "  (recommended)" if n == q["recommended"] else ""
                    print(f"{indent}      {n}. {opt}{rec}")
                if q["tradeoffs"]:
                    print(f"{indent}    trade-offs: {q['tradeoffs']}")
                for d in q["dissent"]:
                    picked = "none of the options" if d["option"] is None else f"option {d['option'] + 1}"
                    print(f"{indent}    a blind answer disagreed ({picked}): {d['answer']}")


def _print_history(h: dict[str, Any]) -> None:
    item = h["item"]
    print(f"#{item['id']} [{item['state']}] {item['title'] or item['request']}")
    for e in h["events"]:
        if e["type"] == "transition":
            print(f"  {e['at']}  {e['from'] or '-'} -> {e['to']}  ({e['detail']})")
        elif e["type"] == "run":
            where = f" on {e['server']}" if e["server"] else ""
            print(f"  {e['at']}  {e['runner']} {e['skill']} attempt {e['attempt']}{where}: {e['outcome']}" + (f" - {e['error']}" if e["error"] else ""))
        else:
            print(f"  {e['at']}  {e['type']}: {e['detail']}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "module-test":
        from swarm.modules.testing import run_module_tests

        return run_module_tests(args.path, args.pytest_args)
    swarm = Swarm()
    try:
        match args.command:
            case "new":
                r = swarm.new_project(args.name)
                print(f"Created project {r['name']} in {r['folder']}")
            case "propose":
                print(f"Proposed item #{swarm.propose(args.project, args.text)}")
            case "research":
                print(f"Added research question #{swarm.research(args.project, args.question)}")
            case "run":
                swarm.run(until_idle=args.until_idle)
            case "status":
                data = swarm.status(args.project)
                print(json.dumps(data, indent=1)) if args.json else _print_status(data)
            case "history":
                h = swarm.history(args.item)
                print(json.dumps(h, indent=1, default=str)) if args.json else _print_history(h)
            case "answer":
                r = swarm.answer(args.question, option=args.option, text=args.text)
                print(f"Answered. Item #{r['item_id']}" + (f" moved to {r['moved_to']}." if r["moved_to"] else "."))
            case "retry":
                swarm.retry(args.item)
                print(f"Item #{args.item} will be tried again.")
            case "reject":
                ids = swarm.reject(args.item)
                print("Rejected " + ", ".join(f"#{i}" for i in ids) if ids else "Nothing to reject.")
            case "impact":
                swarm.set_impact(args.item, args.impact)
                print(f"Item #{args.item} now has impact {args.impact}.")
    except SwarmError as e:
        print(f"swarm: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        swarm.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
