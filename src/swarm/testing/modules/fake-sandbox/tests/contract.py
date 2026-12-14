from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest


def arrange(module_type, scenario, tmp_path):
    if scenario == "confines":
        return None  # the fake confines nothing
    here = Path(__file__).resolve().parents[1]
    return load_module(ModuleDir(path=here, manifest=read_manifest(here), builtin=False), "contract", {})
