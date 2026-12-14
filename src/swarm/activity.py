"""What Swarm is doing, as lines of text: everything history records about items (worker
runs, moves, stalls, what the operator did), reported once, as it is recorded.

It follows the database rather than being told, so it also reports what another process
records, such as a command the operator runs in another terminal while `swarm run` is going.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from swarm.db import Db
from swarm.items import item_label

MAX_TEXT = 500


class Activity:
    def __init__(self, db: Db):
        """Reports what is recorded from now on."""
        self.db = db
        self._seen = db.last_recorded()
        self._running: set[int] = set()  # runs reported as started and not yet as ended

    def new(self) -> list[str]:
        """A line for each thing recorded since this was last asked, oldest first."""
        transitions, runs, events = self.db.recorded_after(*self._seen)
        ended = self.db.ended_runs(self._running)
        self._seen = (
            max([self._seen[0], *(r["id"] for r in transitions)]),
            max([self._seen[1], *(r["id"] for r in runs)]),
            max([self._seen[2], *(r["id"] for r in events)]),
        )
        entries: list[tuple[str, str]] = []
        for r in transitions:
            if r["from_state"] is None:
                entries.append((r["created_at"], _line(r, r["created_at"], f"created in {r['to_state']}: {item_label(r)}")))
            else:
                entries.append((r["created_at"], _line(r, r["created_at"], f"{r['from_state']} -> {r['to_state']} ({_one_line(r['reason'])})")))
        for r in runs:
            where = f" on {r['server']}" if r["server"] else ""
            what = f"{r['skill']} started{where} with {r['model']} ({r['runs_on']}, attempt {r['attempt']})"
            entries.append((r["started_at"], _line(r, r["started_at"], what)))
            if r["ended_at"] is None:
                self._running.add(r["id"])
            else:
                ended.append(r)
        for r in ended:
            self._running.discard(r["id"])
            what = f"{r['skill']} {r['outcome']} after {_seconds(r['started_at'], r['ended_at'])}"
            if r["error"]:
                what += f": {_one_line(r['error'])}"
            entries.append((r["ended_at"], _line(r, r["ended_at"], what)))
        for r in events:
            entries.append((r["created_at"], _line(r, r["created_at"], f"{r['kind']}: {_one_line(r['detail'])}")))
        entries.sort(key=lambda e: e[0])  # a stable sort: a run's start stays before its end
        return [line for _, line in entries]


def _line(row: Any, at: str, what: str) -> str:
    return f"{datetime.fromisoformat(at).astimezone():%H:%M:%S}  {row['project']} #{row['item_number']}  {what}"


def _one_line(text: str | None) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= MAX_TEXT else flat[:MAX_TEXT] + "…"


def _seconds(started: str, ended: str) -> str:
    seconds = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    return f"{seconds:.1f}s" if seconds < 10 else f"{seconds:.0f}s"
