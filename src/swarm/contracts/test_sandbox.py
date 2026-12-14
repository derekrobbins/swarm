"""Contract suite for the Sandbox module type.

contract.py arranges "default" (any instance) and "confines" (an instance that really
confines, or None where it cannot, such as bubblewrap off Linux).
"""

from __future__ import annotations

import subprocess
import sys

import pytest

MODULE_TYPE = "sandbox"

WRITE = "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('x')"


def _dirs(tmp_path):
    wc = tmp_path / "wc"
    (wc / ".swarm").mkdir(parents=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return wc, scratch


def _run(prefix, path):
    return subprocess.run([*prefix, sys.executable, "-c", WRITE, str(path)], capture_output=True, text=True)


def test_availability_is_reported(subject):
    assert isinstance(subject.make("default").available(), bool)


def test_a_command_runs_inside_the_sandbox_and_may_write_its_working_copy(subject, tmp_path):
    sandbox = subject.make("default")
    if not sandbox.available():
        pytest.skip("sandbox not available here")
    wc, scratch = _dirs(tmp_path)
    prefix = sandbox.command_prefix(str(wc), [str(scratch)], [str(wc / ".swarm")])
    assert all(isinstance(p, str) for p in prefix)
    assert _run(prefix, wc / "out.txt").returncode == 0 and (wc / "out.txt").exists()
    assert _run(prefix, scratch / "out.txt").returncode == 0


def test_a_confined_command_cannot_write_read_only_paths_or_outside_its_working_copy(subject, tmp_path):
    sandbox = subject.make("confines")
    wc, scratch = _dirs(tmp_path)
    outside = tmp_path / "outside.txt"
    prefix = sandbox.command_prefix(str(wc), [str(scratch)], [str(wc / ".swarm")])
    assert _run(prefix, wc / ".swarm" / "config.yaml").returncode != 0
    assert not (wc / ".swarm" / "config.yaml").exists()
    assert _run(prefix, outside).returncode != 0
    assert not outside.exists()
