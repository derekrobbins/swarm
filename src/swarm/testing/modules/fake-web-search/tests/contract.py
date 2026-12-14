from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest


def arrange(module_type, scenario, tmp_path):
    here = Path(__file__).resolve().parents[1]
    md = ModuleDir(path=here, manifest=read_manifest(here), builtin=False)
    return load_module(md, "contract", {"pages": {"https://example.test/contract": "This is the Swarm contract page."}})
