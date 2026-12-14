from swarm.modules.loader import load_module
from swarm.modules.manifest import read_manifest
from swarm.modules.loader import ModuleDir
from pathlib import Path

RESPONSES = {
    "report": {"result": {"answer": "42"}},
    "failure": {"error": "the model server returned an error"},
    "no_report": {"error": "the run ended without a report"},
    "hang": {"hang": 60},
}


def arrange(module_type, scenario, tmp_path):
    from swarm.testing.script import Script

    if scenario not in RESPONSES:
        return None
    Script(tmp_path / "script").write({"contract": [RESPONSES[scenario]]})
    here = Path(__file__).resolve().parents[1]
    md = ModuleDir(path=here, manifest=read_manifest(here), builtin=False)
    return load_module(md, "contract", {"script": str(tmp_path / "script")})
