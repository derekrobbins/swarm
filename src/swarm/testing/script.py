"""Scripted responses for the fake Harness and Model modules.

A script directory holds script.json:

    {"responses": {"<skill>": [response, ...], "<skill>#<item id>": [response, ...]}}

and the fakes keep their progress in consumed.json next to it, so a script survives Swarm
being started again by each command. A response is one of:

    {"result": {...}}                     a result, valid or not
    {"result": {...}, "files": {p: text}}  harness only: write files into the working copy first
    {"result": ..., "tool_calls": [{"name": n, "args": {...}}]}  harness only: call bridged tools first
    {"error": "message"}                  the worker fails
    {"hang": seconds}                     the worker runs until its time limit, then fails
    {"hang": seconds, "stubborn": true}   harness only: ignores its time limit until cancelled
    {"delay": seconds, ...}               wait this long, then act on the rest of the response
    {"raise": "message"}                  the module raises

Responses for a key are used in order; once used up, the last one repeats.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()


class Script:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    @property
    def _script_file(self) -> Path:
        return self.dir / "script.json"

    @property
    def _consumed_file(self) -> Path:
        return self.dir / "consumed.json"

    @property
    def calls_file(self) -> Path:
        return self.dir / "calls.jsonl"

    def write(self, responses: dict[str, list[dict[str, Any]]]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self._script_file.write_text(json.dumps({"responses": responses}, indent=1), encoding="utf-8")
        if self._consumed_file.exists():
            self._consumed_file.unlink()

    def add(self, key: str, *responses: dict[str, Any]) -> None:
        with _LOCK:
            data = self._load()
            data["responses"].setdefault(key, []).extend(responses)
            self.dir.mkdir(parents=True, exist_ok=True)
            self._script_file.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def _load(self) -> dict[str, Any]:
        if not self._script_file.exists():
            return {"responses": {}}
        return json.loads(self._script_file.read_text(encoding="utf-8"))

    def next(self, skill: str, item_number: Any) -> dict[str, Any]:
        with _LOCK:
            data = self._load()
            consumed = json.loads(self._consumed_file.read_text(encoding="utf-8")) if self._consumed_file.exists() else {}
            for key in (f"{skill}#{item_number}", skill):
                responses = data["responses"].get(key)
                if responses:
                    i = consumed.get(key, 0)
                    consumed[key] = i + 1
                    self._consumed_file.write_text(json.dumps(consumed), encoding="utf-8")
                    return responses[min(i, len(responses) - 1)]
        return {"error": f"no scripted response for skill {skill!r}"}

    def record_call(self, request: dict[str, Any]) -> None:
        with _LOCK:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.calls_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(request, default=str) + "\n")

    def calls(self) -> list[dict[str, Any]]:
        if not self.calls_file.exists():
            return []
        return [json.loads(line) for line in self.calls_file.read_text(encoding="utf-8").splitlines()]
