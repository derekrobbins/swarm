from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest

RESPONSES = {
    "report": {"result": {"answer": "42"}},
    "failure": {"error": "500 from the model server"},
    "invalid_json": {"error": "the response was not JSON"},
}


def arrange(module_type, scenario, tmp_path):
    from swarm.testing.script import Script

    if scenario not in RESPONSES:
        return None
    Script(tmp_path / "script").write({"contract": [RESPONSES[scenario]]})
    here = Path(__file__).resolve().parents[1]
    return load_module(ModuleDir(path=here, manifest=read_manifest(here), builtin=False), "contract", {"script": str(tmp_path / "script")})
