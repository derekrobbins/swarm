"""Pytest plugin that runs the shared contract suites against a module.

Each suite in this package declares MODULE_TYPE and uses the `subject` fixture. The suite
runs once for every module under test that provides that type: the module given with
--swarm-module, or, when none is given, every module the module sources in the
`swarm_module_sources` ini setting hold and every fake module.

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

from swarm.config import source_dirs
from swarm.modules.loader import ModuleDir, discover, load_module, module_dir

FAKES_DIR = Path(__file__).resolve().parents[1] / "testing" / "modules"

_ARRANGERS: dict[Path, Any] = {}
_ALL: list[ModuleDir] = []


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--swarm-module", action="append", default=[], help="module directory to check")
    parser.addini("swarm_module_sources", type="linelist", default=[],
                  help="module sources whose modules are checked when no --swarm-module is given")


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
            return load_module(self.module_dir.path, profile_name="contract")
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
        return [module_dir(Path(p)) for p in given]
    if not _ALL:
        _ALL.extend(discover([*source_dirs(config.getini("swarm_module_sources")), FAKES_DIR]).values())
    return _ALL


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "subject_dir" not in metafunc.fixturenames:
        return
    module_type = getattr(metafunc.module, "MODULE_TYPE")
    dirs = [md for md in modules_under_test(metafunc.config) if module_type in md.manifest.provides]
    metafunc.parametrize("subject_dir", dirs, ids=[md.name for md in dirs])


@pytest.fixture
def subject(request: pytest.FixtureRequest, subject_dir: ModuleDir, tmp_path: Path) -> Subject:
    return Subject(module_dir=subject_dir, module_type=getattr(request.module, "MODULE_TYPE"), tmp_path=tmp_path)
