"""Running a module's own tests together with the contract suites for the module types it declares."""

from __future__ import annotations

from pathlib import Path

from swarm.contracts import suite_for
from swarm.errors import SwarmError
from swarm.modules.loader import module_dir, preflight


def run_module_tests(path: str, extra_args: list[str] | None = None) -> int:
    import pytest

    try:
        md = module_dir(Path(path).resolve())
        preflight(md)
    except SwarmError as e:
        print(f"swarm: {e}")
        return 2
    targets = [str(suite_for(t)) for t in md.manifest.provides]
    own = md.path / md.manifest.tests
    if own.is_dir():
        targets.append(str(own))
    args = ["--import-mode=importlib", "-p", "no:cacheprovider", "--swarm-module", str(md.path), *targets, *(extra_args or [])]
    return int(pytest.main(args))
