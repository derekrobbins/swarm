from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest
from swarm.testing.http import RecordedServer, Response

REPLIES = {
    "report": Response(200, {"choices": [{"message": {"role": "assistant", "content": '{"answer": "42"}'}}]}),
    "failure": Response(500, {"error": {"message": "model crashed"}}),
    "invalid_json": Response(200, {"choices": [{"message": {"role": "assistant", "content": "The answer is 42."}}]}),
}


def arrange(module_type, scenario, tmp_path):
    if scenario not in REPLIES:
        return None
    server = RecordedServer({("POST", "/v1/chat/completions"): REPLIES[scenario]})
    here = Path(__file__).resolve().parents[1]
    module = load_module(ModuleDir(path=here, manifest=read_manifest(here), builtin=True), "contract", {})
    return module, server.url + "/v1"
