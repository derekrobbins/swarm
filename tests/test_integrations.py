"""Optional module types: Code Hosting, Issue Tracking, Project Management and Sandbox."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from driver import FAKES_DIR, LEAF, Driver

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    return Driver(tmp_path, monkeypatch)


def test_with_code_hosting_there_is_one_pull_request_per_top_level_item_and_its_merge_finishes_the_item(h):
    h.write_central(modules={"code_hosting": {"module": "fake-code-hosting"}})
    h.new(verification=PASS)
    hosting = json.loads(h.hosting_state.read_text())
    assert hosting["published"][0]["name"] == "app"

    h.script.write(LEAF)
    item = h.propose()
    h.run()
    h.run()
    hosting = json.loads(h.hosting_state.read_text())
    assert list(hosting["pulls"]) == ["1"]
    pr = hosting["pulls"]["1"]
    assert pr["branch"] == f"swarm/{item}" and pr["base"] == "main" and pr["title"] == "Add a greeting"
    assert h.item(item)["state"] == "merge"
    assert h.history(item)["facts"]["pull_request"]["url"].endswith("/pull/1")

    hosting["pulls"]["1"]["merged"] = True  # the operator merges the pull request
    h.hosting_state.write_text(json.dumps(hosting))
    h.run()
    assert h.item(item)["state"] == "done"


def test_items_are_mirrored_outward_as_issues_and_board_cards(h):
    h.write_central(modules={"issue_tracking": {"module": "fake-mirror"}, "project_management": {"module": "fake-mirror"}})
    h.new(verification=PASS)
    h.script.write(LEAF)
    item = h.propose("say hello")
    mirror = json.loads(h.mirror_state.read_text())
    assert mirror["issues"]["issues-1"]["item"]["state"] == "classify"

    h.run()
    mirror = json.loads(h.mirror_state.read_text())
    assert list(mirror["issues"]) == ["issues-1"]
    issue = mirror["issues"]["issues-1"]["item"]
    assert issue["number"] == item and issue["title"] == "Add a greeting" and issue["state"] == "merge"
    card = mirror["board"]["board-1"]
    assert card["column"] == "merge" and "grill-arch" in card["columns"]


def test_a_change_made_in_the_tracker_does_not_change_the_item(h):
    h.write_central(modules={"issue_tracking": {"module": "fake-mirror"}})
    h.new(verification=PASS)
    item = h.propose("say hello")
    state = json.loads(h.mirror_state.read_text())
    state["issues"]["issues-1"]["item"]["state"] = "done"
    h.mirror_state.write_text(json.dumps(state))
    assert h.item(item)["state"] == "classify"


def test_swarm_behaves_identically_when_mirroring_fails(h):
    h.write_central(
        modules={"issue_tracking": {"module": "fake-mirror"}, "project_management": {"module": "fake-mirror"}},
        profiles={"fake-mirror": {"default": {"state": str(h.mirror_state), "fail": True}}},
    )
    h.new(verification=PASS)
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.path(item)[-1] == "merge" and not h.item(item)["stalled"]
    assert any(e["type"] == "mirror_failed" for e in h.history(item)["events"])


def test_harness_workers_are_started_inside_the_sandbox_with_project_configuration_read_only(h):
    h.write_central(modules={"sandbox": {"module": "fake-sandbox"}})
    folder = h.new(verification=PASS)
    h.script.write(LEAF)
    h.propose()
    h.run()
    calls = h.script.calls()
    code = next(c for c in calls if c["context"]["skill"] == "code")
    prefix = code["command_prefix"]
    assert prefix[1].endswith("run.py") and prefix[-1] == "--"
    assert f"--write={code['working_copy']}" in prefix
    assert f"--write={code['scratch']}" in prefix
    assert f"--ro={Path(code['working_copy']) / '.swarm'}" in prefix
    assert f"--ro={folder / '.swarm'}" in prefix
    # The Harness module's own files (an extension it loads into the worker, say) may be installed
    # anywhere, the operator's home included, so the worker is shown the module's directory.
    assert f"--ro={FAKES_DIR / 'fake-harness'}" in prefix
    classify = next(c for c in calls if c["context"]["skill"] == "classify")
    assert classify["command_prefix"][0] == prefix[0]  # a worker with no working copy is confined too
    assert f"--write={classify['scratch']}" in classify["command_prefix"] and classify["working_copy"] == classify["scratch"]


def test_without_a_sandbox_workers_still_get_only_their_declared_tools(h):
    h.new(verification=PASS)
    h.script.write(LEAF)
    h.propose()
    h.run()
    code = next(c for c in h.script.calls() if c["context"]["skill"] == "code")
    assert code["command_prefix"] == []
