"""A Sandbox that confines nothing: its prefix is a marker the fake agent ignores."""

from __future__ import annotations

from typing import Any


class FakeSandbox:
    def __init__(self, settings: dict[str, Any]):
        pass

    def available(self) -> bool:
        return True

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        return ["fake-sandbox", f"--write={working_copy}", *[f"--write={p}" for p in writable], *[f"--ro={p}" for p in read_only], "--"]


def create(settings: dict[str, Any]) -> FakeSandbox:
    return FakeSandbox(settings)
