"""The Pi module with the real Pi, against a local stand-in model server. Skipped without Pi.

This needs no network and no model: the stand-in server streams one tool call to
swarm_report. It checks that the command line, the extension and the event parsing work
with Pi itself, not only with recorded streams.
"""

import json
import shutil
import sys
from pathlib import Path

import pytest

from swarm.modules.loader import load_module
from swarm.testing.http import RecordedServer, Response
from swarm.testing.requests import harness_request

MODULE_DIR = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("pi") is None or sys.platform == "win32", reason="Pi is not installed")


def _sse(chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def _tool_call_stream(name, args):
    base = {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "stand-in"}
    return _sse([
        {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
            {"index": 0, "id": "call_1", "type": "function", "function": {"name": name, "arguments": ""}}]}, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": json.dumps(args)}}]}, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
    ])


def _request(tmp_path, url):
    return harness_request(tmp_path, instructions="Report the answer.", inputs="What is the answer?", time_limit=60,
                         server={"url": url, "api_key": None},  # a local model server usually needs no key
                         model={"id": "stand-in", "context_window": 16384, "thinking": None})


def test_real_pi_reports_through_the_swarm_extension(tmp_path):
    server = RecordedServer({("POST", "/v1/chat/completions"): Response(
        200, _tool_call_stream("swarm_report", {"answer": "42"}), {"Content-Type": "text/event-stream"})})
    pi = load_module(MODULE_DIR)
    out = pi.run(_request(tmp_path, server.url + "/v1"))
    assert out["ok"], out["error"] + "\n" + out["log"][-3000:]
    assert out["result"] == {"answer": "42"}
    sent = server.requests[0].json()
    names = {t["function"]["name"] for t in sent.get("tools", [])}
    assert "swarm_report" in names and "read" in names and "bash" not in names
    assert sent["model"] == "stand-in"


def test_real_pi_failing_server_is_a_failure(tmp_path):
    server = RecordedServer({("POST", "/v1/chat/completions"): Response(500, {"error": {"message": "model crashed"}})})
    pi = load_module(MODULE_DIR)
    req = _request(tmp_path, server.url + "/v1")
    req["time_limit"] = 90
    out = pi.run(req)
    assert out["ok"] is False
