"""Running a module's own tests together with the contract suites for the module types it declares."""

from __future__ import annotations

from pathlib import Path

from swarm.errors import SwarmError
from swarm.modules.loader import ModuleDir, check_contracts, missing_packages
from swarm.modules.manifest import read_manifest


def run_module_tests(path: str, extra_args: list[str] | None = None) -> int:
    import pytest

    module_dir = Path(path).resolve()
    try:
        manifest = read_manifest(module_dir)
        md = ModuleDir(path=module_dir, manifest=manifest, builtin=False)
        check_contracts(md)
    except SwarmError as e:
        print(f"swarm: {e}")
        return 2
    missing = missing_packages(md)
    if missing:
        print(f"swarm: module {manifest.name!r} needs packages that are not installed: {', '.join(missing)}")
        return 2
    suites = Path(__file__).resolve().parents[1] / "contracts"
    targets = [str(suites / f"test_{t}.py") for t in manifest.provides]
    own = module_dir / manifest.tests
    if own.is_dir():
        targets.append(str(own))
    args = ["--import-mode=importlib", "-p", "no:cacheprovider", "--swarm-module", str(module_dir), *targets, *(extra_args or [])]
    return int(pytest.main(args))
