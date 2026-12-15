"""The Pi module against a stand-in process that replays recorded event streams."""

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
import yaml

from swarm.testing.requests import harness_request
from swarm.testing.siblings import load_sibling

HERE = Path(__file__).resolve().parent
stand_in = load_sibling(__file__, "contract").stand_in

def _run(tmp_path, stream_name, agents=None, **changes):
    stream = tmp_path / f"{stream_name}.jsonl"
    shutil.copy(HERE / "streams" / f"{stream_name}.jsonl", stream)
    req = harness_request(tmp_path, **{
        "time_limit": 20, "server": {"url": "http://gpu:8080/v1", "api_key": "sekrit-key"},
        "model": {"id": "qwen4", "context_window": 32768, "thinking": "low"}, **changes})
    out = stand_in(stream, agents=agents).run(req)
    argv_file = stream.with_suffix(".argv.json")
    started: Any = json.loads(argv_file.read_text()) if argv_file.exists() else None  # None if Pi never started
    return out, started, Path(req["scratch"])


def _agent(directory, name, body="You are careful.", **front):
    """Write an agent file: front matter, then the persona."""
    directory.mkdir(parents=True, exist_ok=True)
    front = {"description": f"The {name}.", **front}
    (directory / f"{name}.md").write_text(f"---\n{yaml.safe_dump(front)}---\n{body}\n", encoding="utf-8")


def _tools(started):
    return started["argv"][started["argv"].index("--tools") + 1].split(",")


SEARCH_WEB = {"name": "search_web", "description": "d", "parameters": {"type": "object"}}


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


# Agents (ADR 0014)


def test_a_worker_runs_as_its_agent_with_the_persona_before_the_instructions(tmp_path):
    agents = tmp_path / "agents"
    _agent(agents, "reviewer", body="You are a strict reviewer.")
    out, started, _ = _run(tmp_path, "report", agents=agents, options={"agent": "reviewer"})
    assert out["ok"], out
    argv = started["argv"]
    system = argv[argv.index("--system-prompt") + 1]
    assert system.startswith(
        "You are a strict reviewer.\n\nRead README.md and report the answer.\n\nWhen you have finished, call swarm_report")
    assert "dispatch_agent" not in _tools(started) and not started["env"].get("SWARM_SUBAGENTS")


def test_a_worker_naming_no_agent_runs_with_the_skill_instructions_alone(tmp_path):
    _, started, _ = _run(tmp_path, "report", agents=tmp_path / "agents", options={})
    argv = started["argv"]
    assert argv[argv.index("--system-prompt") + 1].startswith("Read README.md and report the answer.\n\nWhen")


def test_an_agent_narrows_the_skills_tools_and_never_widens_them(tmp_path):
    agents = tmp_path / "agents"
    _agent(agents, "reader", tools=["read", "grep", "bash", "edit"])
    _, started, _ = _run(tmp_path, "report", agents=agents, options={"agent": "reader"},
                         tools=["read_files"], bridged_tools=[SEARCH_WEB])
    assert set(_tools(started)) == {"swarm_report", "read", "grep", "search_web"}


def test_check_options_refuses_a_missing_agent_a_model_and_a_second_level_of_subagents(tmp_path):
    agents = tmp_path / "agents"
    _agent(agents, "lead", agents=["deep"])
    _agent(agents, "deep", agents=["helper"])
    _agent(agents, "helper")
    _agent(agents, "chooser", model="big-model")
    _agent(agents, "orphaned", agents=["ghost"])
    pi = stand_in(tmp_path / "unused.jsonl", agents=agents)
    assert pi.check_options({}) == []
    assert pi.check_options({"agent": "helper"}) == []
    [missing] = pi.check_options({"agent": "ghost"})
    assert "no agent named 'ghost'" in missing
    [model] = pi.check_options({"agent": "chooser"})
    assert "agent 'chooser'" in model and "model" in model
    [nested] = pi.check_options({"agent": "lead"})
    assert "subagent 'deep'" in nested and "one level" in nested
    [missing_subagent] = pi.check_options({"agent": "orphaned"})
    assert "subagent 'ghost'" in missing_subagent


@pytest.mark.parametrize("text, problem", [
    ("You have no front matter.\n", "front matter"),
    ("---\ndescription: [unclosed\n---\nPersona.\n", "front matter"),
    ("---\ntools: [read]\n---\nPersona.\n", "description"),
    ("---\ndescription: d\ntools: [read, teleport]\n---\nPersona.\n", "teleport"),
    ("---\ndescription: d\ncolour: red\n---\nPersona.\n", "colour"),
    ("---\ndescription: d\n---\n\n", "persona"),
])
def test_check_options_refuses_an_agent_file_that_is_not_in_the_format(tmp_path, text, problem):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "odd.md").write_text(text, encoding="utf-8")
    [refused] = stand_in(tmp_path / "unused.jsonl", agents=agents).check_options({"agent": "odd"})
    assert "agent 'odd'" in refused and problem in refused


def test_check_options_refuses_an_agent_when_no_agents_directory_is_set(tmp_path):
    [refused] = stand_in(tmp_path / "unused.jsonl").check_options({"agent": "reviewer"})
    assert "no agent named 'reviewer'" in refused and "agents" in refused


def test_a_worker_whose_agent_is_gone_fails_without_starting_pi(tmp_path):
    out, started, _ = _run(tmp_path, "report", agents=tmp_path / "agents", options={"agent": "ghost"})
    assert out["ok"] is False and "no agent named 'ghost'" in out["error"]
    assert started is None


def test_a_persona_listing_subagents_is_given_the_dispatch_tool(tmp_path):
    agents = tmp_path / "agents"
    _agent(agents, "lead", tools=["read", "grep", "bash"], agents=["scout", "fixer"])
    _agent(agents, "scout", body="You look around.", tools=["read", "edit"])
    _agent(agents, "fixer", body="You fix things.")
    _, started, scratch = _run(tmp_path, "report", agents=agents, options={"agent": "lead"},
                               tools=["read_files", "run_commands"], bridged_tools=[SEARCH_WEB])
    assert set(_tools(started)) == {"swarm_report", "read", "grep", "bash", "search_web", "dispatch_agent"}
    env = started["env"]
    subagents_file = Path(env["SWARM_SUBAGENTS"])
    assert scratch.resolve() in subagents_file.resolve().parents
    subagents = json.loads(subagents_file.read_text())
    assert set(subagents) == {"scout", "fixer"}
    assert subagents["scout"]["prompt"] == "You look around." and subagents["scout"]["tools"] == ["read"]
    assert subagents["fixer"]["prompt"] == "You fix things." and subagents["fixer"]["tools"] == ["read", "grep", "bash"]
    # A subagent runs the same Pi on the worker's model, with no extensions: it cannot report or dispatch.
    command = json.loads(env["SWARM_PI_COMMAND"])
    assert command[:2] == [sys.executable, str(HERE / "stand_in_pi.py")]
    assert command[command.index("--provider") + 1] == "swarm" and command[command.index("--model") + 1] == "qwen4"
    assert command[command.index("--agent-dir") + 1] == str(scratch / "pi-agent")
    for flag in ("--mode", "-p", "--no-extensions", "--offline", "--no-approve"):
        assert flag in command
    assert "-e" not in command and "--system-prompt" not in command and "--tools" not in command


# The extension's dispatch_agent, run under Node with a stand-in for the child Pi

CHILD = textwrap.dedent("""\
    import json, sys, time
    log, args = sys.argv[1], sys.argv[2:]
    start = time.time()
    time.sleep(0.3)
    with open(log, "a") as f:
        f.write(json.dumps({"argv": args, "start": start, "end": time.time()}) + "\\n")
    print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "working"}], "stopReason": "toolUse"}}))
    print(json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "done: " + args[-1]}], "stopReason": "stop"}}))
    """)


def test_dispatch_agent_runs_one_subagent_at_a_time_with_its_own_tools(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("the extension is JavaScript; without Node there is nothing to run it")
    child, log = tmp_path / "child.py", tmp_path / "children.jsonl"
    child.write_text(CHILD, encoding="utf-8")
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"type": "object"}), encoding="utf-8")
    subagents = tmp_path / "subagents.json"
    subagents.write_text(json.dumps({
        "scout": {"description": "Looks around.", "prompt": "You look around.", "tools": ["read"]},
        "fixer": {"description": "Fixes things.", "prompt": "You fix things.", "tools": ["read", "bash"]},
    }), encoding="utf-8")
    env = {"PATH": "", "SWARM_RESULT_SCHEMA": str(schema), "SWARM_SUBAGENTS": str(subagents),
           "SWARM_PI_COMMAND": json.dumps([sys.executable, str(child), str(log)])}
    ran = subprocess.run(
        [node, str(HERE / "run_extension.mjs"), str(HERE.parent / "swarm-extension.js"), "dispatch_agent",
         json.dumps({"agent": "scout", "task": "look"}), json.dumps({"agent": "fixer", "task": "@notes.md fix"})],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    results = [json.loads(line) for line in ran.stdout.splitlines()]
    assert len(results) == 2
    first, second = sorted((json.loads(line) for line in log.read_text().splitlines()), key=lambda c: c["start"])
    assert first["end"] <= second["start"], "two subagents ran at once"
    for result, call, task, prompt, tools in [(results[0], first, "look", "You look around.", "read"),
                                              (results[1], second, "@notes.md fix", "You fix things.", "read,bash")]:
        argv = call["argv"]
        # Pi reads a message starting with @ as a file to include, even after --: the task never starts one.
        assert not argv[-1].startswith("@") and argv[-1].endswith(task)
        assert result["content"][0]["text"] == "done: " + argv[-1]
        assert argv[argv.index("--tools") + 1] == tools
        assert argv[argv.index("--system-prompt") + 1] == prompt


def test_dispatch_agent_is_not_registered_without_subagents(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("the extension is JavaScript; without Node there is nothing to run it")
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"type": "object"}), encoding="utf-8")
    ran = subprocess.run(
        [node, str(HERE / "run_extension.mjs"), str(HERE.parent / "swarm-extension.js"), "dispatch_agent", "{}"],
        env={"PATH": "", "SWARM_RESULT_SCHEMA": str(schema)}, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 2 and "no tool named dispatch_agent" in ran.stderr


def test_swarm_checks_at_startup_that_the_configured_pi_command_starts():
    from swarm.modules.loader import load_module

    pi = HERE.parent
    assert load_module(pi, {}).start_command() == ["pi", "--version"]
    assert load_module(pi, {"command": ["bash", "/opt/pi/pi"]}).start_command() == ["bash", "/opt/pi/pi", "--version"]
