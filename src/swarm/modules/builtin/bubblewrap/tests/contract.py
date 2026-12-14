from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest


def arrange(module_type, scenario, tmp_path):
    here = Path(__file__).resolve().parents[1]
    module = load_module(ModuleDir(path=here, manifest=read_manifest(here), builtin=True), "contract", {})
    if scenario == "confines" and not module.available():
        return None
    return module
