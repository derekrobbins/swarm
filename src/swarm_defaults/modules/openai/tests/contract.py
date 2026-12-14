from pathlib import Path

from swarm.modules.loader import load_module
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
    module = load_module(here)
    return module, server.url + "/v1"
