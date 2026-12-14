"""Contract suite for the Agent module type.

A module's contract.py arranges these scenarios: "report" (the worker reports
{"answer": "42"}), "failure" (the model server fails the response), "no_report" (the run
ends without reporting) and "hang" (the run would never end on its own).
"""

from __future__ import annotations

import threading
import time

from swarm.environment import worker_environment

MODULE_TYPE = "agent"

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False}


def request(tmp_path, run_id="1", time_limit=30.0):
    wc = tmp_path / "wc"
    wc.mkdir(exist_ok=True)
    (wc / "README.md").write_text("The answer is 42.\n", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    return {
        "run_id": run_id,
        "context": {"skill": "contract", "item_id": 1, "project": "contract", "state": "contract"},
        "instructions": "Read README.md and report the answer.",
        "inputs": "## request\n\nWhat is the answer?",
        "feedback": None,
        "schema": SCHEMA,
        "time_limit": time_limit,
        "server": {"url": "http://127.0.0.1:9/v1", "api_key": None},
        "model": {"id": "contract-model", "context_window": 8192, "thinking": None},
        "tools": ["read_files"],
        "bridged_tools": [],
        "tool_bridge": None,
        "working_copy": str(wc),
        "scratch": str(scratch),
        "command_prefix": [],
        "environment": worker_environment([]),
    }


def test_a_reported_result_is_returned(subject, tmp_path):
    out = subject.make("report").run(request(tmp_path))
    assert out["ok"] is True
    assert out["result"] == {"answer": "42"}
    assert isinstance(out["log"], str)


def test_a_failed_model_response_is_a_failure_even_if_the_process_exits_cleanly(subject, tmp_path):
    out = subject.make("failure").run(request(tmp_path))
    assert out["ok"] is False
    assert isinstance(out["error"], str) and out["error"]
    assert isinstance(out["log"], str)


def test_a_run_that_never_reports_is_a_failure(subject, tmp_path):
    out = subject.make("no_report").run(request(tmp_path))
    assert out["ok"] is False and out["error"]


def test_cancel_ends_a_running_worker_promptly(subject, tmp_path):
    agent = subject.make("hang")
    outcome = {}
    t = threading.Thread(target=lambda: outcome.update(out=agent.run(request(tmp_path, run_id="7", time_limit=60))))
    t.start()
    time.sleep(0.5)
    started = time.monotonic()
    agent.cancel("7")
    t.join(10)
    assert not t.is_alive(), "the worker was still running 10s after cancel"
    assert time.monotonic() - started < 10
    assert outcome["out"]["ok"] is False


def test_the_module_ends_a_run_that_outlives_its_time_limit(subject, tmp_path):
    agent = subject.make("hang")
    started = time.monotonic()
    out = agent.run(request(tmp_path, run_id="8", time_limit=1))
    assert out["ok"] is False
    assert time.monotonic() - started < 10
