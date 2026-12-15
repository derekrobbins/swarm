"""The Swarm db: the single source of truth for items (ADR 0001).

One central SQLite file holds projects, repositories, items, blockers, facts, findings,
retained web pages, and the permanent history of worker runs and transitions, which goes
only when the operator removes its project.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from swarm.errors import SwarmError

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repositories (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL UNIQUE REFERENCES projects(id),
    location TEXT NOT NULL,
    main_branch TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    number INTEGER NOT NULL,  -- the item number: its place in its project's one sequence, from 1
    parent_id INTEGER REFERENCES items(id),
    via TEXT,
    request TEXT NOT NULL,
    title TEXT,
    kind TEXT,
    impact INTEGER,
    impact_override INTEGER,
    state TEXT NOT NULL,
    origin TEXT,
    claim TEXT,
    claimed_at TEXT,
    stalled INTEGER NOT NULL DEFAULT 0,
    stalled_reason TEXT,
    depth INTEGER NOT NULL DEFAULT 0,
    rest_until REAL NOT NULL DEFAULT 0,
    wakes INTEGER NOT NULL DEFAULT 0,
    visit_epoch INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (project_id, number)
);
CREATE TABLE IF NOT EXISTS blockers (
    item_id INTEGER NOT NULL REFERENCES items(id),
    blocker_id INTEGER NOT NULL REFERENCES items(id),
    via TEXT,  -- what made it a blocker: the fact that created the items, or that named them
    PRIMARY KEY (item_id, blocker_id)
);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    name TEXT NOT NULL,
    value TEXT,
    run_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS facts_item ON facts(item_id, name, id);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    run_id INTEGER,
    field TEXT NOT NULL,
    claim TEXT NOT NULL,
    source TEXT NOT NULL,
    quote TEXT NOT NULL,
    kept INTEGER NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fetched (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    run_id INTEGER,
    url TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    state TEXT NOT NULL,
    skill TEXT NOT NULL,
    runs_on TEXT NOT NULL,
    model TEXT,
    server TEXT,
    attempt INTEGER NOT NULL,
    inputs TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    outcome TEXT,
    result TEXT,
    error TEXT,
    log TEXT
);
CREATE TABLE IF NOT EXISTS transitions (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    from_state TEXT,
    to_state TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id),
    kind TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS working_copies (
    id INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id),
    item_id INTEGER NOT NULL REFERENCES items(id),
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mirrors (
    item_id INTEGER NOT NULL REFERENCES items(id),
    module_type TEXT NOT NULL,
    external_id TEXT NOT NULL,
    PRIMARY KEY (item_id, module_type)
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _dump(v: Any) -> str | None:
    return None if v is None else json.dumps(v)


def _load(v: str | None) -> Any:
    return None if v is None else json.loads(v)


class Db:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            columns = {r["name"] for r in self._conn.execute("PRAGMA table_info(items)")}
            if columns and "number" not in columns:
                self._conn.close()
                raise SwarmError(f"{path} was made by an older Swarm, before items were numbered within their"
                                 " project, and cannot be upgraded; delete it to start afresh")
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def q(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        rows = self.q(sql, params)
        return rows[0] if rows else None

    def x(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return cur.lastrowid or 0

    # Projects and repositories

    def add_project(self, name: str, folder: str, location: str, main_branch: str) -> int:
        with self.tx() as c:
            pid = c.execute("INSERT INTO projects(name, folder, created_at) VALUES (?,?,?)", (name, folder, now())).lastrowid
            c.execute(
                "INSERT INTO repositories(project_id, location, main_branch) VALUES (?,?,?)",
                (pid, location, main_branch),
            )
        assert pid is not None
        return pid

    def projects(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM projects ORDER BY id")

    def project(self, name_or_id: str | int) -> sqlite3.Row | None:
        if isinstance(name_or_id, int):
            return self.one("SELECT * FROM projects WHERE id=?", (name_or_id,))
        return self.one("SELECT * FROM projects WHERE name=?", (name_or_id,))

    def remove_project(self, project_id: int) -> list[int]:
        """Delete the project and everything recorded about it and its items, and return the
        runs it deleted. Refuses, deleting nothing, while a worker has claimed one of its items."""
        items = "SELECT id FROM items WHERE project_id=?"
        with self.tx() as c:
            claimed = [f"#{r['number']}" for r in c.execute(
                "SELECT number FROM items WHERE project_id=? AND claim IS NOT NULL ORDER BY number", (project_id,))]
            if claimed:
                raise SwarmError(f"a worker is on {', '.join(claimed)}; stop `swarm run` first (a claim left by"
                                 " a crashed `swarm run` is released when it next starts)")
            runs = [r["id"] for r in c.execute(f"SELECT id FROM runs WHERE item_id IN ({items})", (project_id,))]
            c.execute(f"DELETE FROM blockers WHERE item_id IN ({items}) OR blocker_id IN ({items})", (project_id, project_id))
            for table in ("facts", "findings", "fetched", "runs", "transitions", "events", "working_copies", "mirrors"):
                c.execute(f"DELETE FROM {table} WHERE item_id IN ({items})", (project_id,))
            c.execute("DELETE FROM items WHERE project_id=?", (project_id,))
            c.execute("DELETE FROM repositories WHERE project_id=?", (project_id,))
            c.execute("DELETE FROM projects WHERE id=?", (project_id,))
        return runs

    def repository(self, project_id: int) -> sqlite3.Row:
        """The project's repository; every project has one, until the project is removed."""
        row = self.one("SELECT * FROM repositories WHERE project_id=?", (project_id,))
        if row is None:
            raise SwarmError(f"no project with id {project_id}")
        return row

    # Items

    def add_item(
        self,
        project_id: int,
        request: str,
        state: str,
        *,
        kind: str | None = None,
        title: str | None = None,
        impact: int | None = None,
        parent_id: int | None = None,
        depth: int = 0,
        via: str | None = None,
    ) -> int:
        with self.tx() as c:
            iid = c.execute(
                "INSERT INTO items(project_id, number, parent_id, via, request, title, kind, impact, state, depth, created_at)"
                " VALUES (?, (SELECT COALESCE(MAX(number), 0) + 1 FROM items WHERE project_id=?),?,?,?,?,?,?,?,?,?)",
                (project_id, project_id, parent_id, via, request, title, kind, impact, state, depth, now()),
            ).lastrowid
            c.execute(
                "INSERT INTO transitions(item_id, from_state, to_state, reason, created_at) VALUES (?,?,?,?,?)",
                (iid, None, state, "created", now()),
            )
        assert iid is not None
        return iid

    def item(self, item_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM items WHERE id=?", (item_id,))

    def item_by_number(self, project_id: int, number: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM items WHERE project_id=? AND number=?", (project_id, number))

    def items(self, project_id: int | None = None) -> list[sqlite3.Row]:
        if project_id is None:
            return self.q("SELECT * FROM items ORDER BY id")
        return self.q("SELECT * FROM items WHERE project_id=? ORDER BY id", (project_id,))

    def children(self, item_id: int) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM items WHERE parent_id=? ORDER BY id", (item_id,))

    def dependents(self, item_id: int) -> list[int]:
        """Items that this item blocks."""
        return [r["item_id"] for r in self.q("SELECT item_id FROM blockers WHERE blocker_id=?", (item_id,))]

    def blockers(self, item_id: int) -> list[sqlite3.Row]:
        return self.q(
            "SELECT i.*, b.via AS blocker_via FROM blockers b JOIN items i ON i.id=b.blocker_id"
            " WHERE b.item_id=? ORDER BY i.id", (item_id,)
        )

    def add_blocker(self, item_id: int, blocker_id: int, via: str | None = None) -> None:
        self.x("INSERT OR IGNORE INTO blockers(item_id, blocker_id, via) VALUES (?,?,?)", (item_id, blocker_id, via))

    def describe(self, item_id: int, *, kind: str | None = None, title: str | None = None, impact: int | None = None) -> None:
        """Set whichever of the item's kind, title and impact are given."""
        given = {k: v for k, v in (("kind", kind), ("title", title), ("impact", impact)) if v is not None}
        if given:
            cols = ", ".join(f"{k}=?" for k in given)
            self.x(f"UPDATE items SET {cols} WHERE id=?", (*given.values(), item_id))

    def override_impact(self, item_id: int, impact: int) -> None:
        self.x("UPDATE items SET impact_override=? WHERE id=?", (impact, item_id))

    # Resting and waking. An item counts its wakes, so a rest decided before a wake arrived
    # cannot undo it.

    def wake(self, item_ids: Iterable[int]) -> None:
        ids = list(item_ids)
        marks = ",".join("?" * len(ids))
        self.x(f"UPDATE items SET rest_until=0, wakes=wakes+1 WHERE id IN ({marks})", tuple(ids))

    def wake_all(self) -> None:
        self.x("UPDATE items SET rest_until=0, wakes=wakes+1")

    def rest(self, item_id: int, until: float, wakes: int) -> None:
        """Rest the item until then, unless it has been woken since it counted `wakes`."""
        self.x("UPDATE items SET rest_until=? WHERE id=? AND wakes=?", (until, item_id, wakes))

    def claim(self, item_id: int, token: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE items SET claim=?, claimed_at=? WHERE id=? AND claim IS NULL AND stalled=0",
                (token, now(), item_id),
            )
            return cur.rowcount == 1

    def release(self, item_id: int, token: str | None = None) -> None:
        if token is None:
            self.x("UPDATE items SET claim=NULL, claimed_at=NULL WHERE id=?", (item_id,))
        else:
            self.x("UPDATE items SET claim=NULL, claimed_at=NULL WHERE id=? AND claim=?", (item_id, token))

    def release_all_claims(self) -> list[int]:
        rows = self.q("SELECT id FROM items WHERE claim IS NOT NULL")
        for r in rows:
            self.add_event(r["id"], "claim_released", "released at orchestrator start")
        self.x("UPDATE items SET claim=NULL, claimed_at=NULL WHERE claim IS NOT NULL")
        return [r["id"] for r in rows]

    def move(self, item_id: int, from_state: str, to_state: str, reason: str, origin: str | None = None) -> bool:
        """Move an item if it is still in from_state. Returns False if something else moved it."""
        with self.tx() as c:
            if origin is not None:
                cur = c.execute("UPDATE items SET state=?, origin=? WHERE id=? AND state=?", (to_state, origin, item_id, from_state))
            else:
                cur = c.execute("UPDATE items SET state=? WHERE id=? AND state=?", (to_state, item_id, from_state))
            if cur.rowcount != 1:
                return False
            c.execute(
                "INSERT INTO transitions(item_id, from_state, to_state, reason, created_at) VALUES (?,?,?,?,?)",
                (item_id, from_state, to_state, reason, now()),
            )
        return True

    def visits(self, item_id: int, state: str) -> int:
        item = self.item(item_id)
        assert item is not None
        row = self.one(
            "SELECT COUNT(*) AS n FROM transitions WHERE item_id=? AND to_state=? AND id>?",
            (item_id, state, item["visit_epoch"]),
        )
        return row["n"] if row else 0

    def visit_counts(self, item_id: int) -> dict[str, int]:
        """Entries into each state since the item last started afresh."""
        item = self.item(item_id)
        assert item is not None
        rows = self.q(
            "SELECT to_state, COUNT(*) AS n FROM transitions WHERE item_id=? AND id>? GROUP BY to_state",
            (item_id, item["visit_epoch"]),
        )
        return {r["to_state"]: r["n"] for r in rows}

    def stall(self, item_id: int, reason: str) -> None:
        self.x("UPDATE items SET stalled=1, stalled_reason=? WHERE id=?", (reason, item_id))
        self.add_event(item_id, "stalled", reason)

    def start_afresh(self, item_id: int) -> None:
        """Clear the item's stall, count its visits from now, and wake it."""
        self.x(
            "UPDATE items SET stalled=0, stalled_reason=NULL, rest_until=0, wakes=wakes+1,"
            " visit_epoch=(SELECT COALESCE(MAX(id), 0) FROM transitions WHERE item_id=?) WHERE id=?",
            (item_id, item_id),
        )

    # Facts

    def set_fact(self, item_id: int, name: str, value: Any, run_id: int | None = None) -> None:
        self.x(
            "INSERT INTO facts(item_id, name, value, run_id, created_at) VALUES (?,?,?,?,?)",
            (item_id, name, _dump(value), run_id, now()),
        )

    def facts(self, item_id: int) -> dict[str, Any]:
        rows = self.q(
            "SELECT name, value FROM facts WHERE id IN (SELECT MAX(id) FROM facts WHERE item_id=? GROUP BY name)",
            (item_id,),
        )
        out = {r["name"]: _load(r["value"]) for r in rows}
        return {k: v for k, v in out.items() if v is not None}

    # Findings and retained pages

    def add_finding(self, item_id: int, run_id: int | None, field: str, claim: str, source: str, quote: str, kept: bool, reason: str | None) -> None:
        self.x(
            "INSERT INTO findings(item_id, run_id, field, claim, source, quote, kept, reason, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (item_id, run_id, field, claim, source, quote, int(kept), reason, now()),
        )

    def findings(self, item_id: int, kept_only: bool = True) -> list[sqlite3.Row]:
        sql = "SELECT * FROM findings WHERE item_id=?" + (" AND kept=1" if kept_only else "") + " ORDER BY id"
        return self.q(sql, (item_id,))

    def add_fetched(self, item_id: int, run_id: int | None, url: str, content: str) -> None:
        self.x(
            "INSERT INTO fetched(item_id, run_id, url, content, created_at) VALUES (?,?,?,?,?)",
            (item_id, run_id, url, content, now()),
        )

    def fetched(self, item_id: int, url: str) -> list[str]:
        return [r["content"] for r in self.q("SELECT content FROM fetched WHERE item_id=? AND url=? ORDER BY id", (item_id, url))]

    # Runs, events and history

    def start_run(self, item_id: int, state: str, skill: str, runs_on: str, attempt: int, inputs: str, model: str | None, server: str | None) -> int:
        return self.x(
            "INSERT INTO runs(item_id, state, skill, runs_on, model, server, attempt, inputs, started_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (item_id, state, skill, runs_on, model, server, attempt, inputs, now()),
        )

    def end_run(self, run_id: int, outcome: str, result: Any = None, error: str | None = None,
                log: str | None = None, ended_at: str | None = None) -> None:
        self.x(
            "UPDATE runs SET ended_at=?, outcome=?, result=?, error=?, log=? WHERE id=?",
            (ended_at or now(), outcome, _dump(result), error, log, run_id),
        )

    def add_event(self, item_id: int, kind: str, detail: str | None = None) -> None:
        self.x("INSERT INTO events(item_id, kind, detail, created_at) VALUES (?,?,?,?)", (item_id, kind, detail, now()))

    # What was recorded, across every item, for reporting it as it happens

    def last_recorded(self) -> tuple[int, int, int]:
        """The newest transition, run and event recorded so far."""
        row = self.one("SELECT (SELECT COALESCE(MAX(id), 0) FROM transitions), (SELECT COALESCE(MAX(id), 0) FROM runs),"
                       " (SELECT COALESCE(MAX(id), 0) FROM events)")
        assert row is not None
        return (row[0], row[1], row[2])

    def recorded_after(self, transition: int, run: int, event: int) -> tuple[list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row]]:
        """The transitions, runs and events recorded after those, each with its item's
        title and request and its project's name."""
        return (self._recorded("transitions", "r.id > ?", (transition,)), self._recorded("runs", "r.id > ?", (run,)),
                self._recorded("events", "r.id > ?", (event,)))

    def ended_runs(self, run_ids: Iterable[int]) -> list[sqlite3.Row]:
        """Those of the given runs that have ended."""
        ids = list(run_ids)
        if not ids:
            return []
        return self._recorded("runs", f"r.ended_at IS NOT NULL AND r.id IN ({','.join('?' * len(ids))})", tuple(ids))

    def _recorded(self, table: str, where: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
        return self.q(
            f"SELECT r.*, i.number AS item_number, i.title, i.request, p.name AS project FROM {table} r JOIN items i ON i.id = r.item_id"
            f" JOIN projects p ON p.id = i.project_id WHERE {where} ORDER BY r.id", params)

    def history(self, item_id: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in self.q("SELECT * FROM transitions WHERE item_id=?", (item_id,)):
            out.append({"at": r["created_at"], "type": "transition", "from": r["from_state"], "to": r["to_state"], "detail": r["reason"]})
        for r in self.q("SELECT * FROM runs WHERE item_id=?", (item_id,)):
            out.append({
                "at": r["started_at"], "type": "run", "state": r["state"], "skill": r["skill"], "runs_on": r["runs_on"],
                "model": r["model"], "server": r["server"], "attempt": r["attempt"], "outcome": r["outcome"],
                "inputs": r["inputs"], "result": _load(r["result"]), "error": r["error"], "log": r["log"],
                "ended_at": r["ended_at"], "detail": f"{r['skill']}: {r['outcome']}" + (f" ({r['error']})" if r["error"] else ""),
            })
        for r in self.q("SELECT * FROM events WHERE item_id=?", (item_id,)):
            out.append({"at": r["created_at"], "type": r["kind"], "detail": r["detail"]})
        out.sort(key=lambda e: e["at"])
        return out

    # Working copies and mirrors

    def add_working_copy(self, repository_id: int, item_id: int, path: str) -> None:
        self.x("INSERT OR REPLACE INTO working_copies(repository_id, item_id, path, created_at) VALUES (?,?,?,?)", (repository_id, item_id, path, now()))

    def remove_working_copy(self, path: str) -> None:
        self.x("DELETE FROM working_copies WHERE path=?", (path,))

    def working_copies(self) -> list[sqlite3.Row]:
        return self.q(
            "SELECT w.*, i.claim AS claim, r.location AS location FROM working_copies w"
            " JOIN items i ON i.id=w.item_id JOIN repositories r ON r.id=w.repository_id"
        )

    def mirror_id(self, item_id: int, module_type: str) -> str | None:
        row = self.one("SELECT external_id FROM mirrors WHERE item_id=? AND module_type=?", (item_id, module_type))
        return row["external_id"] if row else None

    def set_mirror_id(self, item_id: int, module_type: str, external_id: str) -> None:
        self.x("INSERT OR REPLACE INTO mirrors(item_id, module_type, external_id) VALUES (?,?,?)", (item_id, module_type, external_id))

