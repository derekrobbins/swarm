"""Sandbox with bubblewrap (Linux only).

The whole filesystem is mounted read-only, the operator's home is replaced by an empty
tmpfs, and only the working copy and the worker's scratch directory are mounted writable.
Read-only paths (the project configuration) are mounted read-only over the top. The
network stays open, as the worker must reach the model server.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any


class Bubblewrap:
    def __init__(self, settings: dict[str, Any]):
        self.binary = settings.get("binary") or "bwrap"
        self.expose = [str(Path(p).expanduser()) for p in settings.get("expose") or []]
        self.home = str(Path.home())

    def available(self) -> bool:
        return sys.platform.startswith("linux") and shutil.which(self.binary) is not None

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        args = [self.binary, "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                "--tmpfs", self.home]
        for p in self.expose:
            if Path(p).exists():
                args += ["--ro-bind", p, p]
        for p in [working_copy, *writable]:
            args += ["--bind", p, p]
        for p in read_only:
            if Path(p).exists():
                args += ["--ro-bind", p, p]
        args += ["--chdir", working_copy, "--"]
        return args


def create(settings: dict[str, Any]) -> Bubblewrap:
    return Bubblewrap(settings)
