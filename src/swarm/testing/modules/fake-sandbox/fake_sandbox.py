"""A Sandbox that confines nothing. Its prefix runs the command and records, as arguments,
what it was asked to allow."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

RUNNER = str(Path(__file__).with_name("run.py"))


class FakeSandbox:
    def __init__(self, settings: dict[str, Any]):
        self._available = settings.get("available", True)
        self._hide = [str(Path(p)) for p in settings.get("hide") or []]

    def available(self) -> bool:
        return bool(self._available)

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        return [sys.executable, RUNNER, f"--write={working_copy}", *[f"--write={p}" for p in writable],
                *[f"--ro={p}" for p in read_only], *[f"--hide={p}" for p in self._hide], "--"]

    def hidden(self, path: str) -> str | None:
        for d in self._hide:
            if Path(path).resolve().is_relative_to(Path(d).resolve()):
                return f"{path} is hidden by the fake sandbox: show {d}"
        return None


def create(settings: dict[str, Any]) -> FakeSandbox:
    return FakeSandbox(settings)
