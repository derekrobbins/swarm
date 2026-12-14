"""Pytest plugin that runs the shared contract suites against a module.

Each suite in this package declares MODULE_TYPE and uses the `subject` fixture. The suite
runs once for every module under test that provides that type: the module given with
--swarm-module, or, when Swarm runs its own tests, every built-in and fake module.

A module whose environment needs arranging (a stand-in server, a recorded event stream)
puts `contract.py` in its tests directory with:

    def arrange(module_type: str, scenario: str, tmp_path: Path) -> object | None

returning a module instance set up so the named scenario happens, or None to skip it.
Without one, the module is loaded with an empty profile.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest

_ARRANGERS: dict[Path, Any] = {}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--swarm-module", action="append", default=[], help="module directory to check")


@dataclass
class Subject:
    module_dir: ModuleDir
    module_type: str
    tmp_path: Path

    def make(self, scenario: str = "default") -> Any:
        arrange = _arranger(self.module_dir)
        if arrange is None:
            if scenario != "default":
                pytest.skip(f"{self.module_dir.name} has no contract.py to arrange {scenario!r}")
            return load_module(self.module_dir, "contract", {})
        instance = arrange(self.module_type, scenario, self.tmp_path)
        if instance is None:
            pytest.skip(f"{self.module_dir.name} cannot arrange {scenario!r} here")
        return instance


def _arranger(md: ModuleDir) -> Any:
    path = md.path / md.manifest.tests / "contract.py"
    if not path.is_file():
        return None
    if path not in _ARRANGERS:
        spec = importlib.util.spec_from_file_location(f"swarm_contract_{md.name.replace('-', '_')}", path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _ARRANGERS[path] = mod.arrange
    return _ARRANGERS[path]


def modules_under_test(config: pytest.Config) -> list[ModuleDir]:
    given = config.getoption("--swarm-module")
    if given:
        return [ModuleDir(path=Path(p), manifest=read_manifest(Path(p)), builtin=False) for p in given]
    return list(getattr(config, "swarm_contract_modules", []))


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "subject_dir" not in metafunc.fixturenames:
        return
    module_type = getattr(metafunc.module, "MODULE_TYPE")
    dirs = [md for md in modules_under_test(metafunc.config) if module_type in md.manifest.provides]
    metafunc.parametrize("subject_dir", dirs, ids=[md.name for md in dirs])


@pytest.fixture
def subject(request: pytest.FixtureRequest, subject_dir: ModuleDir, tmp_path: Path) -> Subject:
    return Subject(module_dir=subject_dir, module_type=getattr(request.module, "MODULE_TYPE"), tmp_path=tmp_path)
