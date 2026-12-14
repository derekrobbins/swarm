"""The Pi module against a stand-in process that replays recorded event streams."""

import json
import shutil
from pathlib import Path

from swarm.testing.requests import harness_request
from swarm.testing.siblings import load_sibling

HERE = Path(__file__).resolve().parent
stand_in = load_sibling(__file__, "contract").stand_in

def _run(tmp_path, stream_name, **changes):
    stream = tmp_path / f"{stream_name}.jsonl"
    shutil.copy(HERE / "streams" / f"{stream_name}.jsonl", stream)
    req = harness_request(tmp_path, **{
        "time_limit": 20, "server": {"url": "http://gpu:8080/v1", "api_key": "sekrit-key"},
        "model": {"id": "qwen4", "context_window": 32768, "thinking": "low"}, **changes})
    out = stand_in(stream).run(req)
    started = json.loads(stream.with_suffix(".argv.json").read_text())
    return out, started, Path(req["scratch"])


def test_pi_runs_non_interactively_with_its_own_directories_and_explicit_trust(tmp_path):
    out, started, scratch = _run(tmp_path, "report")
    argv = started["argv"]
    assert out["ok"] and out["result"] == {"answer": "42"}
    for flag in ("--mode", "-p", "--no-approve", "--no-extensions", "--no-skills", "--offline"):
        assert flag in argv
    assert argv[argv.index("--agent-dir") + 1] == str(scratch / "pi-agent")
    assert argv[argv.index("--session-dir") + 1] == str(scratch / "pi-sessions")
    assert argv[argv.index("-e") + 1].endswith("swarm-extension.js")
    assert argv[argv.index("--thinking") + 1] == "low"
    assert Path(started["cwd"]).resolve() == (tmp_path / "wc").resolve()


def test_every_file_pi_is_pointed_at_is_in_the_runs_scratch_directory_or_the_modules_own(tmp_path):
    # A Sandbox shows a worker its working copy, its scratch directory and the Harness module's
    # directory, and may hide everything else.
    _, started, scratch = _run(tmp_path, "report")
    argv, env = started["argv"], started["env"]
    for path in [argv[argv.index("--agent-dir") + 1], argv[argv.index("--session-dir") + 1],
                 env["SWARM_RESULT_SCHEMA"], env["SWARM_TOOLS"]]:
        assert scratch.resolve() in Path(path).resolve().parents, f"{path} is outside the run's scratch directory"
    assert Path(argv[argv.index("-e") + 1]).resolve() == (HERE.parent / "swarm-extension.js").resolve()


def test_the_model_server_and_context_window_are_declared_to_pi(tmp_path):
    _, started, scratch = _run(tmp_path, "report")
    models = json.loads((scratch / "pi-agent" / "models.json").read_text())
    provider = models["providers"]["swarm"]
    assert provider["baseUrl"] == "http://gpu:8080/v1" and provider["api"] == "openai-completions"
    assert provider["models"][0]["id"] == "qwen4" and provider["models"][0]["contextWindow"] == 32768
    assert provider["apiKey"] == "$SWARM_MODEL_API_KEY"
    assert "sekrit-key" not in json.dumps(models)  # the key is passed through the environment only
    assert started["env"]["SWARM_MODEL_API_KEY"] == "sekrit-key"
    settings = json.loads((scratch / "pi-agent" / "settings.json").read_text())
    assert settings["compaction"]["reserveTokens"] < 32768 and settings["defaultProjectTrust"] == "never"


def test_a_model_server_that_needs_no_key_is_declared_with_a_stand_in_key(tmp_path):
    # Pi refuses to run a provider it has no key for ("No API key found for swarm"), and its
    # documentation says to give a server that needs none a dummy key, which the server ignores.
    _, started, scratch = _run(tmp_path, "report", server={"url": "http://gpu:8080/v1", "api_key": None})
    provider = json.loads((scratch / "pi-agent" / "models.json").read_text())["providers"]["swarm"]
    key = provider["apiKey"]
    assert key and not key.startswith(("$", "!")), "the key must be a literal Pi can use as it stands"
    assert "authHeader" not in provider


def test_abstract_tools_map_to_pi_tools_and_the_reporting_tool_is_always_offered(tmp_path):
    _, started, _ = _run(tmp_path, "report", tools=["read_files", "edit_files"],
                         bridged_tools=[{"name": "search_web", "description": "d", "parameters": {"type": "object"}}])
    tools = started["argv"][started["argv"].index("--tools") + 1].split(",")
    assert tools[0] == "swarm_report"
    assert set(tools) == {"swarm_report", "read", "grep", "find", "ls", "edit", "write", "search_web"}
    assert "bash" not in tools


def test_the_result_schema_is_given_to_the_extension_without_refs(tmp_path):
    schema = {"type": "object", "properties": {"q": {"$ref": "#/$defs/Q"}}, "$defs": {"Q": {"type": "string"}}}
    _, started, scratch = _run(tmp_path, "report", schema=schema)
    written = json.loads(Path(started["env"]["SWARM_RESULT_SCHEMA"]).read_text())
    assert written == {"type": "object", "properties": {"q": {"type": "string"}}}


def test_a_failed_response_with_a_clean_exit_is_a_failure(tmp_path):
    out, _, _ = _run(tmp_path, "failure")
    assert out["ok"] is False and "model crashed" in out["error"]


def test_a_run_that_never_reports_is_a_failure(tmp_path):
    out, _, _ = _run(tmp_path, "no_report")
    assert out == {**out, "ok": False, "error": "the run ended without calling swarm_report"}


def test_a_report_pi_rejected_against_the_schema_does_not_count(tmp_path):
    out, _, _ = _run(tmp_path, "rejected_report")
    assert out["ok"] is False


def test_the_module_ends_pi_at_the_time_limit(tmp_path):
    out, _, _ = _run(tmp_path, "hang", time_limit=1)
    assert out["ok"] is False and "time limit" in out["error"]


def test_feedback_from_a_rejected_result_reaches_the_prompt(tmp_path):
    _, started, _ = _run(tmp_path, "report", feedback="- answer: missing")
    assert "- answer: missing" in started["argv"][-1]


def test_a_skill_with_no_tools_and_no_working_copy_runs_in_scratch(tmp_path):
    scratch = tmp_path / "scratch"
    out, started, _ = _run(tmp_path, "report", tools=[], working_copy=str(scratch))
    assert out["ok"] and out["result"] == {"answer": "42"}
    assert Path(started["cwd"]).resolve() == scratch.resolve()
    tools = started["argv"][started["argv"].index("--tools") + 1].split(",")
    assert tools == ["swarm_report"]
