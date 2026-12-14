"""Contract suite for the Model module type.

A module's contract.py arranges: "report" (the server returns {"answer": "42"}),
"failure" (the server returns an error) and "invalid_json" (the server returns text that
is not JSON).
"""

from __future__ import annotations

MODULE_TYPE = "model"

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False}


def request(url: str = "http://127.0.0.1:9/v1"):
    return {
        "run_id": "1",
        "context": {"skill": "contract", "item_id": 1, "project": "contract", "state": "contract"},
        "instructions": "Answer the question.",
        "inputs": "## request\n\nWhat is the answer?",
        "feedback": None,
        "schema": SCHEMA,
        "time_limit": 10,
        "server": {"url": url, "api_key": None},
        "model": {"id": "contract-model", "context_window": 8192, "thinking": None},
    }


def _call(subject, scenario):
    made = subject.make(scenario)
    module, url = made if isinstance(made, tuple) else (made, "http://127.0.0.1:9/v1")
    return module.call(request(url))


def test_a_result_is_returned_as_data(subject):
    out = _call(subject, "report")
    assert out["ok"] is True and out["result"] == {"answer": "42"}
    assert isinstance(out["log"], str)


def test_a_server_error_is_a_failure_not_an_exception(subject):
    out = _call(subject, "failure")
    assert out["ok"] is False and out["error"]


def test_output_that_is_not_json_is_a_failure(subject):
    out = _call(subject, "invalid_json")
    assert out["ok"] is False and out["error"]
