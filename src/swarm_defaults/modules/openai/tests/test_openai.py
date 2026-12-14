from pathlib import Path

from swarm.modules.loader import load_module
from swarm.testing.http import RecordedServer, Response
from swarm.testing.requests import model_request

HERE = Path(__file__).resolve().parents[1]


def _module(**settings):
    return load_module(HERE, settings)


def _request(url, **changes):
    return model_request(url, **{"schema": {"type": "object"}, "time_limit": 5, "server": {"url": url, "api_key": "k"},
                                 "model": {"id": "qwen", "context_window": 8192, "thinking": "low"}, **changes})


def test_the_schema_model_key_and_feedback_are_sent():
    server = RecordedServer({("POST", "/v1/chat/completions"): Response(200, {"choices": [{"message": {"content": "{}"}}]})})
    _module().call(_request(server.url + "/v1", feedback="fix the impact"))
    (req,) = server.requests
    body = req.json()
    assert body["model"] == "qwen"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert body["messages"][-1] == {"role": "user", "content": "fix the impact"}
    assert req.headers["Authorization"] == "Bearer k"
    assert "reasoning_effort" not in body


def test_the_thinking_level_is_sent_in_the_configured_field():
    server = RecordedServer({("POST", "/v1/chat/completions"): Response(200, {"choices": [{"message": {"content": "{}"}}]})})
    _module(thinking_parameter="reasoning_effort", extra_body={"temperature": 0.2}).call(_request(server.url + "/v1"))
    body = server.requests[0].json()
    assert body["reasoning_effort"] == "low" and body["temperature"] == 0.2


def test_a_fenced_json_reply_is_accepted():
    reply = {"choices": [{"message": {"content": "```json\n{\"a\": 1}\n```"}}]}
    server = RecordedServer({("POST", "/v1/chat/completions"): Response(200, reply)})
    assert _module().call(_request(server.url + "/v1"))["result"] == {"a": 1}


def test_an_unreachable_server_is_a_failure():
    out = _module().call(_request("http://127.0.0.1:9/v1"))
    assert out["ok"] is False and "could not reach" in out["error"]
