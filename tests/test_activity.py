"""What `swarm run` prints: everything Swarm records about items, as it is recorded."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from bench import Bench
from driver import LEAF, Driver, included_configuration
from swarm.activity import Activity
from swarm.db import Db

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


def _about(out: str, item: int) -> list[str]:
    return [line for line in out.splitlines() if f" app #{item} " in line]


# swarm run


def test_swarm_run_reports_each_worker_run_and_each_move_of_an_item(h):
    h.script.write(LEAF)
    item = h.propose()
    lines = _about(h.cli("run", "--until-idle"), item)
    assert any("classify started on gpu with m" in line for line in lines)
    assert any(re.search(r"classify ok after \d+(\.\d)?s", line) for line in lines)
    assert any("classify -> " in line for line in lines)
    assert all(re.match(r"\d\d:\d\d:\d\d  app #", line) for line in lines)
    starts = [i for i, line in enumerate(lines) if "classify started" in line]
    ends = [i for i, line in enumerate(lines) if "classify ok" in line]
    assert starts[0] < ends[0], "a run is reported as started before it is reported as ended"


START = r"\d\d:\d\d:\d\d  \S+ #\d+  (\S+) started on (\S+) with (\S+) \((\S+), attempt (\d+)\)"


def test_the_readmes_example_of_a_run_starting_is_what_swarm_run_prints(h):
    h.script.write(LEAF)
    item = h.propose()
    printed = next(line for line in _about(h.cli("run", "--until-idle"), item) if "classify started" in line)
    said = re.fullmatch(START, printed)
    assert said is not None and said.groups() == ("classify", "gpu", "m", "fake-harness", "1"), printed
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    example = next(line for line in readme.splitlines() if " started on " in line)
    shown = re.fullmatch(START, example)
    assert shown is not None, example
    # Its history names the harness module the run went through: the included configuration's.
    assert shown.group(4) == included_configuration()["modules"]["harness"]["module"]


def test_a_failed_worker_and_the_stall_it_leads_to_are_reported_with_their_reasons(h):
    h.script.write({"classify": [{"error": "the model server\nfell over"}]})
    item = h.propose()
    lines = _about(h.cli("run", "--until-idle"), item)
    assert sum("classify failed after" in line and "the model server fell over" in line for line in lines) == 2
    assert any("stalled: classify failed 2 times; last error: the model server fell over" in line for line in lines)


def test_swarm_run_says_when_it_starts_and_when_nothing_is_left(h):
    out = h.cli("run", "--until-idle")
    assert out.splitlines()[0] == "Swarm is running for 1 project: app."
    assert out.splitlines()[-1] == "Nothing left to pick up."


def test_what_happened_before_this_run_is_not_reported_again(h):
    h.script.write(LEAF)
    item = h.propose()
    h.cli("run", "--until-idle")
    assert _about(h.cli("run", "--until-idle"), item) == []


# The activity itself


def test_what_another_process_records_is_reported_once(tmp_path):
    bench = Bench(tmp_path)
    item = bench.create("an item")
    activity = Activity(bench.db)
    elsewhere = Db(tmp_path / "swarm.db")  # the operator, running a command in another terminal
    elsewhere.add_event(item, "retry", "cleared by the operator")
    elsewhere.close()
    (line,) = activity.new()
    assert line.endswith(f"app #{item}  retry: cleared by the operator")
    assert activity.new() == []


def test_a_new_item_is_reported_with_what_it_is(tmp_path):
    bench = Bench(tmp_path)
    activity = Activity(bench.db)
    item = bench.create("Tetris clone\n\nwith sound")
    (line,) = activity.new()
    assert line.endswith(f"app #{item}  created in start: Tetris clone")


def test_a_move_is_reported_with_its_reason(tmp_path):
    bench = Bench(tmp_path)
    item = bench.create("an item")
    activity = Activity(bench.db)
    bench.items.move(item, "end", "moved by the operator")
    (line,) = activity.new()
    assert line.endswith(f"app #{item}  start -> end (moved by the operator)")


def test_a_long_reason_is_kept_to_one_line(tmp_path):
    bench = Bench(tmp_path)
    item = bench.create("an item")
    activity = Activity(bench.db)
    bench.items.stall(item, "first line\n\n  second line\n" + "x" * 2000)
    (line,) = activity.new()
    assert "stalled: first line second line xxx" in line and "\n" not in line
    assert len(line) < 700 and line.endswith("…")
