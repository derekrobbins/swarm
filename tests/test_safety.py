"""Workers never hold the operator's credentials, and run confined where a Sandbox is configured."""

from __future__ import annotations

import os
import sys

import pytest

from driver import LEAF, Driver

LEAKS = f'"{sys.executable}" -c "import os, sys; sys.exit(1 if os.environ.get(\'OPERATOR_TOKEN\') else 0)"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    monkeypatch.setenv("OPERATOR_TOKEN", "ghp_operators_own")
    return Driver(tmp_path, monkeypatch)


def _harness_call(h: Driver, skill: str) -> dict:
    return next(c for c in h.script.calls() if c["context"]["skill"] == skill)


def test_harness_workers_get_only_an_allow_listed_environment(h):
    h.new(verification=LEAKS)
    h.script.write(LEAF)
    h.propose()
    h.run()
    environment = _harness_call(h, "code")["environment"]
    assert "OPERATOR_TOKEN" not in environment
    assert "PATH" in environment


def test_the_verification_command_does_not_see_the_operators_credentials(h):
    h.new(verification=LEAKS)
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.history(item)["facts"]["verification"]["passed"] is True


def test_the_operator_can_pass_named_variables_through_to_workers(h, monkeypatch):
    monkeypatch.setenv("NODE_OPTIONS", "--max-old-space-size=4096")
    h.new(verification=LEAKS, worker_environment=["NODE_OPTIONS"])
    h.script.write(LEAF)
    h.propose()
    h.run()
    environment = _harness_call(h, "code")["environment"]
    assert environment["NODE_OPTIONS"] == "--max-old-space-size=4096"
    assert "OPERATOR_TOKEN" not in environment


def test_the_orchestrator_refuses_to_start_when_the_configured_sandbox_is_unavailable(h):
    h.write_central(modules={"sandbox": {"module": "fake-sandbox"}},
                    profiles={"fake-sandbox": {"default": {"available": False}}})
    h.new(verification=LEAKS)
    h.script.write(LEAF)
    item = h.propose()
    out = h.cli("run", "--until-idle", expect=1)
    assert "fake-sandbox" in out and "not available" in out
    assert h.runs(item) == []


def test_the_unavailable_sandbox_message_says_where_to_turn_it_off_and_following_it_works(h):
    # Set for this platform, as the included configuration sets it: the top level cannot undo it.
    h.write_central(platforms={sys.platform: {"modules": {"sandbox": {"module": "fake-sandbox"}}}},
                    profiles={"fake-sandbox": {"default": {"available": False}}})
    h.new(verification=LEAKS)
    h.script.write(LEAF)
    item = h.propose()
    out = h.cli("run", "--until-idle", expect=1)
    assert ("set `sandbox: null` under `modules:` where the sandbox is chosen: under `platforms:` in the central "
            "configuration when it is chosen there, or in the project's .swarm/config.yaml") in out
    assert "`modules: {sandbox: null}`" not in out
    h.write_project_config({"verification": LEAKS, "modules": {"sandbox": None}})
    h.run()
    assert h.path(item)[-1] == "merge"


def test_the_projects_own_repository_is_read_only_inside_the_sandbox(h):
    h.write_central(modules={"sandbox": {"module": "fake-sandbox"}})
    folder = h.new(verification=LEAKS)
    h.script.write(LEAF)
    h.propose()
    h.run()
    prefix = _harness_call(h, "code")["command_prefix"]
    assert f"--ro={folder}" in prefix
    assert f"--write={folder}" not in prefix


# The harness must start the way a worker's will, or swarm run refuses before any item stalls.

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="runs a #! script")


def _program(directory, name: str, text: str):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def _harness_starts_with(h: Driver, command: list[str], **sandbox) -> None:
    h.write_central(modules={"sandbox": {"module": "fake-sandbox"}},
                    profiles={"fake-harness": {"default": {"script": str(h.script.dir), "start_command": command}},
                              "fake-sandbox": {"default": sandbox}})
    h.new(verification=LEAKS)
    h.script.write(LEAF)


def test_swarm_refuses_to_start_when_the_harness_program_is_not_on_the_path(h):
    _harness_starts_with(h, ["no-such-harness-program", "--version"])
    item = h.propose()
    out = h.cli("run", "--until-idle", expect=1)
    assert "project 'app': the harness does not start the way a worker's will: `no-such-harness-program --version`" in out
    assert "no-such-harness-program is not on the PATH swarm run was started with" in out
    assert h.runs(item) == [] and h.item(item)["stalled"] is False


@posix_only
def test_swarm_refuses_to_start_when_the_sandbox_hides_the_harness_program_and_says_what_shows_it(h, tmp_path, monkeypatch):
    tools = tmp_path / "home" / ".tools"
    _program(tools, "harness-program", "#!/bin/sh\nexit 0\n")
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    _harness_starts_with(h, ["harness-program", "--version"], hide=[str(tools)])
    out = h.cli("run", "--until-idle", expect=1)
    assert f"{tools / 'harness-program'} is hidden by the fake sandbox: show {tools}" in out


@posix_only
def test_a_missing_interpreter_named_on_the_harness_programs_first_line_is_named(h, tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    _program(tools, "harness-program", "#!/usr/bin/env no-such-interpreter\n")
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    _harness_starts_with(h, ["harness-program", "--version"])
    out = h.cli("run", "--until-idle", expect=1)
    assert "no-such-interpreter is not on the PATH swarm run was started with" in out


def test_a_harness_that_starts_lets_swarm_run(h):
    _harness_starts_with(h, [sys.executable, "--version"])
    item = h.propose()
    h.run()
    assert h.path(item)[-1] == "merge"
