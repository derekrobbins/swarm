from pathlib import Path

from swarm.modules.loader import load_module

RESPONSES = {
    "report": {"result": {"answer": "42"}},
    "failure": {"error": "the model server returned an error"},
    "no_report": {"error": "the run ended without a report"},
    "hang": {"hang": 60},
    "tool_call": {"tool_calls": [{"name": "lookup", "args": {"key": "answer"}}], "result": {"answer": "42"}},
}


def arrange(module_type, scenario, tmp_path):
    from swarm.testing.script import Script

    if scenario not in RESPONSES:
        return None
    Script(tmp_path / "script").write({"contract": [RESPONSES[scenario]]})
    here = Path(__file__).resolve().parents[1]
    return load_module(here, {"script": str(tmp_path / "script")})
