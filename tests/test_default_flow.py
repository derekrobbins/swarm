"""Items driven through every row of the default machine, observed through status and history."""

from __future__ import annotations

import pytest

from driver import LEAF, Driver


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    return Driver(tmp_path, monkeypatch)


def test_new_project_has_a_repository_an_empty_configuration_and_agent_instructions(h):
    folder = h.new(verification=None)
    assert (folder / ".git").exists()
    assert "GLOSSARY.md" in (folder / "AGENTS.md").read_text()
    assert "docs/adr/" in (folder / "AGENTS.md").read_text()
    config = (folder / ".swarm" / "config.yaml").read_text()
    assert all(line.startswith("#") or not line.strip() for line in config.splitlines())
    assert h.status() == [{"project": "app", "folder": str(folder), "items": [], "error": None}]
    assert "AGENTS.md" in h.git("ls-files")


def test_a_project_name_cannot_be_registered_twice(h):
    h.new()
    assert "already registered" in h.cli("new", "app", expect=1)


def test_a_small_feature_goes_from_proposal_to_done_once_the_operator_merges(h):
    h.new()
    h.script.write(LEAF)
    item = h.propose("say hello")
    assert h.item(item)["state"] == "classify"

    h.run()
    assert h.path(item) == [
        "classify", "expand", "grill-arch", "grill", "record", "spec", "code", "review", "merge",
    ]
    status = h.item(item)
    assert status == {**status, "kind": "feature", "impact": 3, "title": "Add a greeting", "state": "merge",
                      "stalled": False, "claimed": False}
    # Swarm merged the leaf into the item's integration branch, never into main.
    assert "hello.txt" in h.git("ls-tree", "--name-only", "swarm/" + str(item))
    assert "hello.txt" not in h.git("ls-tree", "--name-only", "main")

    h.run()  # still waiting for the operator
    assert h.item(item)["state"] == "merge"

    h.operator_merges(item)
    h.run()
    assert h.item(item)["state"] == "done"
    facts = h.history(item)["facts"]
    assert facts["verification"]["passed"] is True
    assert facts["change"]["paths"] == ["hello.txt"]


def test_every_worker_run_is_recorded_with_its_inputs(h):
    h.new()
    h.script.write(LEAF)
    item = h.propose("say hello")
    h.run()
    runs = h.runs(item)
    assert [r["skill"] for r in runs] == ["classify", "expand", "grill-arch", "grill", "record", "spec", "code", "review"]
    assert all(r["outcome"] == "ok" for r in runs)
    classify = runs[0]
    assert classify["runs_on"] == "fake-harness" and classify["server"] == "gpu"
    # A worker sees only the facts its skill declares.
    assert classify["inputs"] == "## request\n\nsay hello"



def test_each_worker_runs_as_the_agent_its_state_names(h):
    h.new()
    h.script.write(LEAF)
    h.propose("say hello")
    h.run()
    agents = {c["context"]["skill"]: c["options"].get("agent") for c in h.script.calls()}
    assert agents == {
        "classify": None, "expand": None, "grill-arch": "architect", "grill": "reviewer", "record": None,
        "spec": "architect", "code": "coder", "review": "reviewer",
    }

@pytest.mark.parametrize("kind", ["feature", "bug", "project"])
def test_every_kind_of_work_follows_the_same_machine_to_the_operators_merge(h, kind):
    # Constraints and preferences also check for conflicts first: see test_constraints.py.
    h.new()
    h.script.write({**LEAF, "classify": [{"result": {"kind": kind, "impact": 2, "title": kind}}]})
    item = h.propose(f"a {kind}")
    h.run()
    assert h.path(item) == [
        "classify", "expand", "grill-arch", "grill", "record", "spec", "code", "review", "merge",
    ]


def test_a_proposed_research_question_is_done_after_expansion(h):
    h.new()
    h.script.write({**LEAF, "classify": [{"result": {"kind": "research_question", "impact": 2, "title": "q"}}]})
    item = h.propose("why is the sky blue?")
    h.run()
    assert h.path(item) == ["classify", "expand", "done"]
