"""Loading a helper file that sits next to a test, without putting its directory on sys.path
(module tests in different directories may use the same file names)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


def load_sibling(test_file: str, name: str) -> ModuleType:
    path = Path(test_file).resolve().with_name(f"{name}.py")
    key = f"swarm_test_helper_{abs(hash(str(path)))}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module
