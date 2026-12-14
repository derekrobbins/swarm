from __future__ import annotations

from pathlib import Path

import pytest

from swarm.modules.loader import discover

FAKES_DIR = Path(__file__).resolve().parent / "src" / "swarm" / "testing" / "modules"


def pytest_configure(config: pytest.Config) -> None:
    # When Swarm runs its own tests, every contract suite runs against every built-in
    # module and every fake module.
    if not config.getoption("--swarm-module"):
        mods = discover([FAKES_DIR]) if FAKES_DIR.is_dir() else discover([])
        config.swarm_contract_modules = list(mods.values())  # type: ignore[attr-defined]
