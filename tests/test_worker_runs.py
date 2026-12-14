"""Running the worker for a skill step: retries, validation feedback, the time limit, the
model server it takes, the run history it leaves, and the tools it is lent."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from bench import MACHINE, Bench, git_module
from swarm.bridge import ToolBridge
from swarm.errors import Stall
from swarm.items import ItemContext
from swarm.modules.contracts import HARNESS, VERSION_CONTROL, WEB_SEARCH
from swarm.paths import Paths
from swarm.servers import ServerPool
from swarm.skills import Skill
from swarm.workers import Workers, first_servers

JUDGE = Skill(name="judge", path=Path("judge.md"), instructions="Judge it.", tools=[],
              time_limit=0.3, working_copy="none")
LOOK = Skill(name="look", path=Path("look.md"), instructions="Look it up.", tools=["search_web"],
             time_limit=10, working_copy="base")

MACHINE_WITH_WORK: dict[str, Any] = {
    **MACHINE,
    "model_servers": {"gpu": {"url": "http://gpu.invalid/v1"}},
    "models": {"m": {"id": "m-1", "servers": ["gpu"], "context_window": 8192}},
    "default_model": "m",
    "limits": {"worker_retries": 1, "validation_retries": 1, "time_limit_grace": 0.1},
    "facts": {**MACHINE["facts"], "notes": {"type": "text"}},
    "states": {
        **MACHINE["states"],
        "start": {"skill": "judge", "reads": ["request"], "writes": ["notes"], "next": ["middle"], "requires": [{"no_fact": "go"}]},
        "middle": {"skill": "look", "reads": ["request"], "writes": ["notes"], "next": ["end"], "requires": [{"fact_true": "go"}]},
    },
}

GOOD = {"ok": True, "result": {"notes": "fine"}, "log": "thought about it"}


class Scripted:
    """A Harness stand-in that gives its replies in order, repeating the last. A reply
    may be a function of the request."""

    def __init__(self, *replies: Any):
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    def _next(self, request: dict[str, Any]) -> Any:
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply(request) if callable(reply) else reply

    call = run = _next

    def cancel(self, run_id: str) -> None:
        pass


@dataclass
class Shared:
    pool: ServerPool
    paths: Paths
    bridge: Any = None


class Setup:
    def __init__(self, tmp_path: Path, **modules: Any):
        self.bench = Bench(tmp_path, MACHINE_WITH_WORK, modules=modules, skills={"judge": JUDGE, "look": LOOK})
        paths = Paths(config_dir=tmp_path / "config", data_dir=tmp_path / "data")
        paths.ensure()
        self.shared = Shared(pool=ServerPool(self.bench.project.config.model_servers), paths=paths)
        self.item = self.bench.create("is it fine?")

    def workers(self, state: str = "start", lease: str | None = None) -> Workers:
        return Workers(self.shared, ItemContext(self.bench.db, self.bench.project, self.item), self.bench.items, state, lease)

    def run(self, state: str = "start") -> None:
        self.workers(state).run(self.bench.project.state(state).work()[0])

    def runs(self) -> list[dict[str, Any]]:
        return [e for e in self.bench.db.history(self.item) if e["type"] == "run"]

    @property
    def facts(self) -> dict[str, Any]:
        return self.bench.db.facts(self.item)


def setup_with_model(tmp_path: Path, *replies: Any) -> tuple[Setup, Scripted]:
    model = Scripted(*replies)
    return Setup(tmp_path, **{HARNESS: model}), model


def test_a_valid_result_is_recorded_and_the_run_is_kept(tmp_path):
    s, model = setup_with_model(tmp_path, GOOD)
    s.run()
    assert s.facts == {"notes": "fine"}
    (run,) = s.runs()
    assert (run["skill"], run["runs_on"], run["outcome"], run["attempt"]) == ("judge", "pi", "ok", 1)
    assert (run["model"], run["server"], run["log"]) == ("m", "gpu", "thought about it")
    (request,) = model.requests
    assert request["instructions"] == "Judge it." and "is it fine?" in request["inputs"]
    assert request["model"]["id"] == "m-1" and request["server"]["url"] == "http://gpu.invalid/v1"
    assert request["schema"]["required"] == ["notes"] and request["feedback"] is None


def test_an_invalid_result_is_sent_back_with_what_was_wrong(tmp_path):
    s, model = setup_with_model(tmp_path, {"ok": True, "result": {"note": "typo"}, "log": ""}, GOOD)
    s.run()
    assert s.facts == {"notes": "fine"}
    assert [(r["outcome"], r["attempt"]) for r in s.runs()] == [("invalid", 1), ("ok", 1)]
    assert "notes" in model.requests[1]["feedback"] and "did not match the required schema" in model.requests[1]["feedback"]


def test_a_worker_that_keeps_returning_invalid_results_stalls_the_item(tmp_path):
    s, _ = setup_with_model(tmp_path, {"ok": True, "result": {}, "log": ""})
    with pytest.raises(Stall, match="judge returned an invalid result 2 times"):
        s.run()
    assert [r["outcome"] for r in s.runs()] == ["invalid", "invalid"] and s.facts == {}


def test_a_failed_worker_is_tried_again_from_the_start(tmp_path):
    s, _ = setup_with_model(tmp_path, {"ok": False, "error": "the server fell over", "log": ""}, GOOD)
    s.run()
    assert [(r["outcome"], r["attempt"], r["error"]) for r in s.runs()] == [("failed", 1, "the server fell over"), ("ok", 2, None)]
    assert s.facts == {"notes": "fine"}


def test_a_worker_that_keeps_failing_stalls_the_item(tmp_path):
    s, _ = setup_with_model(tmp_path, {"ok": False, "error": "the server fell over", "log": ""})
    with pytest.raises(Stall, match="judge failed 2 times; last error: the server fell over"):
        s.run()


def test_a_module_that_raises_is_a_failed_worker_not_a_crash(tmp_path):
    def boom(request):
        raise RuntimeError("boom")

    s, _ = setup_with_model(tmp_path, boom, GOOD)
    s.run()
    assert [(r["outcome"], r["error"]) for r in s.runs()] == [("failed", "RuntimeError: boom"), ("ok", None)]


def test_a_module_that_returns_no_result_is_a_failed_worker(tmp_path):
    s, _ = setup_with_model(tmp_path, "not a mapping", GOOD)
    s.run()
    assert [(r["outcome"], r["error"]) for r in s.runs()] == [("failed", "the module returned no result"), ("ok", None)]


def test_swarm_ends_a_worker_that_outlives_its_time_limit(tmp_path):
    def slow(request):
        time.sleep(1.5)
        return GOOD

    s, _ = setup_with_model(tmp_path, slow, GOOD)
    started = time.monotonic()
    s.run()
    assert time.monotonic() - started < 1.4
    assert [(r["outcome"], r["error"]) for r in s.runs()] == [("timeout", "timed out after 0.3s"), ("ok", None)]


def test_no_model_for_a_skill_stalls_the_item(tmp_path):
    s, _ = setup_with_model(tmp_path, GOOD)
    s.bench.project.config.default_model = None
    with pytest.raises(Stall, match="no model is configured for skill 'judge'"):
        s.run()


def test_each_run_gives_its_model_server_back(tmp_path):
    s, _ = setup_with_model(tmp_path, {"ok": False, "error": "no", "log": ""}, GOOD)
    s.run()
    assert s.shared.pool.try_acquire(["gpu"]) == "gpu"


def test_the_server_reserved_at_pick_up_serves_the_first_worker(tmp_path):
    s, _ = setup_with_model(tmp_path, GOOD)
    lease = s.shared.pool.try_acquire(["gpu"])
    workers = s.workers(lease=lease)
    workers.run(s.bench.project.state("start").work()[0])  # would wait for ever if it asked for a second slot
    workers.release()
    assert s.shared.pool.try_acquire(["gpu"]) == "gpu" and s.shared.pool.try_acquire(["gpu"]) is None


def test_a_reserved_server_no_worker_used_is_given_back(tmp_path):
    s, _ = setup_with_model(tmp_path, GOOD)
    lease = s.shared.pool.try_acquire(["gpu"])
    s.workers(lease=lease).release()
    assert s.shared.pool.try_acquire(["gpu"]) == "gpu"


def test_the_orchestrator_can_ask_which_servers_a_states_first_worker_needs(tmp_path):
    s, _ = setup_with_model(tmp_path, GOOD)
    assert first_servers(s.bench.project, "start") == ["gpu"]
    s.bench.project.config.states["start"].skill, s.bench.project.config.states["start"].action = None, "wait"
    s.bench.project.config.states["start"].reads, s.bench.project.config.states["start"].writes = [], []
    assert first_servers(s.bench.project, "start") is None


# Harness workers


class Web:
    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        return [{"title": "A page", "url": "https://example.test/a", "snippet": f"about {query}"}]

    def fetch(self, url: str) -> dict[str, Any]:
        return {"url": url, "content": "The page says hello."}


def _call_bridge(bridge: dict[str, Any], name: str, args: dict[str, Any]) -> tuple[int, Any]:
    req = urllib.request.Request(
        bridge["url"], data=json.dumps({"name": name, "args": args}).encode(),
        headers={"Authorization": f"Bearer {bridge['token']}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_a_harness_worker_reaches_its_bridged_tools_only_while_it_runs(tmp_path):
    seen: dict[str, Any] = {}

    def look(request):
        seen["request"] = request
        seen["search"] = _call_bridge(request["tool_bridge"], "search_web", {"query": "greetings"})
        seen["fetch"] = _call_bridge(request["tool_bridge"], "fetch_page", {"url": "https://example.test/a"})
        seen["undeclared"] = _call_bridge(request["tool_bridge"], "delete_everything", {})
        return GOOD

    git = git_module()
    s = Setup(tmp_path, **{HARNESS: Scripted(look), WEB_SEARCH: Web(), VERSION_CONTROL: git})
    git.create_repository(s.bench.project.repository_path)
    s.shared.bridge = ToolBridge()
    try:
        s.bench.db.set_fact(s.item, "go", True)
        s.run("middle")
        request = seen["request"]
        assert request["tools"] == [] and {t["name"] for t in request["bridged_tools"]} == {"search_web", "fetch_page"}
        assert Path(request["working_copy"]).name.startswith("item") and Path(request["scratch"]).is_dir()
        assert request["command_prefix"] == [] and "PATH" in request["environment"]
        assert seen["search"] == (200, {"result": [{"title": "A page", "url": "https://example.test/a", "snippet": "about greetings"}]})
        assert seen["fetch"][0] == 200
        assert seen["undeclared"][0] == 403
        assert s.bench.db.fetched(s.item, "https://example.test/a") == ["The page says hello."]
        assert _call_bridge(request["tool_bridge"], "search_web", {"query": "again"})[0] == 403  # the run is over
        assert not Path(request["working_copy"]).exists()
    finally:
        s.shared.bridge.close()


def test_a_skill_without_a_working_copy_runs_through_the_harness_in_its_scratch_directory(tmp_path):
    s, harness = setup_with_model(tmp_path, GOOD)
    s.run()
    (request,) = harness.requests
    assert request["working_copy"] == request["scratch"] and Path(request["scratch"]).is_dir()
    assert request["tools"] == [] and request["bridged_tools"] == [] and request["tool_bridge"] is None
