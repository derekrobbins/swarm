"""Contract suite for the Harness module type.

A module's contract.py arranges these scenarios: "report" (the worker reports
{"answer": "42"}), "failure" (the model server fails the response), "no_report" (the run
ends without reporting), "hang" (the run would never end on its own), "tool_call" (the
worker calls the bridged tool `lookup` with {"key": "answer"}, then reports
{"answer": "42"}) and "worker_process" (as "report"; a module that starts no process of its
own for a worker returns None for it).
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from swarm.bridge import ToolBridge
from swarm.environment import worker_environment
from swarm.modules.contracts import BridgedTool
from swarm.testing import probe
from swarm.testing.requests import harness_request as request

MODULE_TYPE = "harness"

LOOKUP: BridgedTool = {
    "name": "lookup", "description": "Look up a value by its key.",
    "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"], "additionalProperties": False},
}


def test_a_reported_result_is_returned(subject, tmp_path):
    out = subject.make("report").run(request(tmp_path))
    assert out["ok"] is True
    assert out["result"] == {"answer": "42"}
    assert isinstance(out["log"], str)


def test_a_request_carrying_options_is_accepted(subject, tmp_path):
    harness = subject.make("report")
    options = {k: _example(spec.type) for k, spec in subject.module_dir.manifest.options.items()}
    out = harness.run(request(tmp_path, options=options))
    assert out["ok"] is True, out
    check = getattr(harness, "check_options", None)
    if check is not None:
        assert check({}) == []


def _example(setting_type: str) -> Any:
    return {"string": "x", "integer": 1, "number": 1.5, "boolean": True, "list": [], "mapping": {}}[setting_type]


def test_a_failed_model_response_is_a_failure_even_if_the_process_exits_cleanly(subject, tmp_path):
    out = subject.make("failure").run(request(tmp_path))
    assert out["ok"] is False
    assert isinstance(out["error"], str) and out["error"]
    assert isinstance(out["log"], str)


def test_a_run_that_never_reports_is_a_failure(subject, tmp_path):
    out = subject.make("no_report").run(request(tmp_path))
    assert out["ok"] is False and out["error"]


def test_cancel_ends_a_running_worker_promptly(subject, tmp_path):
    harness = subject.make("hang")
    outcome = {}
    t = threading.Thread(target=lambda: outcome.update(out=harness.run(request(tmp_path, run_id="7", time_limit=60.0))))
    t.start()
    time.sleep(0.5)
    started = time.monotonic()
    harness.cancel("7")
    t.join(10)
    assert not t.is_alive(), "the worker was still running 10s after cancel"
    assert time.monotonic() - started < 10
    assert outcome["out"]["ok"] is False


def test_the_module_ends_a_run_that_outlives_its_time_limit(subject, tmp_path):
    harness = subject.make("hang")
    started = time.monotonic()
    out = harness.run(request(tmp_path, run_id="8", time_limit=1.0))
    assert out["ok"] is False
    assert time.monotonic() - started < 10


def test_a_bridged_tool_reaches_swarm_through_the_tool_bridge(subject, tmp_path):
    harness = subject.make("tool_call")
    calls: list[tuple[str, dict[str, Any]]] = []

    def serve(name: str, args: dict[str, Any]) -> Any:
        calls.append((name, args))
        return {"value": "42"}

    bridge = ToolBridge()
    try:
        token = bridge.grant({"lookup"}, serve)
        out = harness.run(request(tmp_path, bridged_tools=[LOOKUP], tool_bridge={"url": bridge.url, "token": token}))
    finally:
        bridge.close()
    assert out["ok"] is True, out
    assert calls == [("lookup", {"key": "answer"})]


def test_a_worker_process_starts_in_the_working_copy_behind_the_command_prefix_with_the_environment_it_is_given(
        subject, tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_CONTRACT_OPERATORS_OWN", "a credential of the operator's")
    harness = subject.make("worker_process")
    started_file = tmp_path / "started.json"
    req = request(tmp_path, command_prefix=probe.prefix(str(started_file)),
                  environment={**worker_environment([]), "SWARM_CONTRACT_GIVEN": "yes"})
    out = harness.run(req)
    assert out["ok"] is True, out
    assert started_file.exists(), "the worker's process was not started behind the command prefix"
    started = json.loads(started_file.read_text())
    assert Path(started["cwd"]).resolve() == Path(req["working_copy"]).resolve()
    assert started["environment"]["SWARM_CONTRACT_GIVEN"] == "yes"
    assert "SWARM_CONTRACT_OPERATORS_OWN" not in started["environment"]
