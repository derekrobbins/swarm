"""Workers never hold the operator's credentials, and run confined where a Sandbox is configured."""

from __future__ import annotations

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
