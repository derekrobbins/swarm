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

    def available(self) -> bool:
        return bool(self._available)

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        return [sys.executable, RUNNER, f"--write={working_copy}", *[f"--write={p}" for p in writable],
                *[f"--ro={p}" for p in read_only], "--"]


def create(settings: dict[str, Any]) -> FakeSandbox:
    return FakeSandbox(settings)
