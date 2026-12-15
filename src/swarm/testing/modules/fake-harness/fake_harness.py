"""A scripted Harness for testing Swarm without a model. See swarm.testing.script."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from swarm.testing.script import Script


class FakeHarness:
    def __init__(self, settings: dict[str, Any]):
        self.script = Script(settings["script"])
        self.agents: list[str] = settings.get("agents") or []  # when set, the only agent names it accepts
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()
        self._start: list[str] = settings.get("start_command") or []

    def start_command(self) -> list[str]:
        return list(self._start)

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        ctx = request.get("context") or {}
        self.script.record_call(request)
        response = self.script.next(ctx.get("skill", ""), ctx.get("item_number"))
        log = f"fake harness ran {ctx.get('skill')}"
        if "delay" in response:
            time.sleep(float(response["delay"]))
        if "raise" in response:
            raise RuntimeError(response["raise"])
        if "hang" in response:
            # A well-behaved harness ends its own run at the time limit; "stubborn" ignores it,
            # so Swarm has to end the worker itself.
            limit = float(response["hang"]) if response.get("stubborn") else float(request.get("time_limit") or response["hang"])
            deadline = time.monotonic() + min(float(response["hang"]), limit)
            while time.monotonic() < deadline:
                with self._lock:
                    if request["run_id"] in self._cancelled:
                        return {"ok": False, "error": "cancelled", "log": log}
                time.sleep(0.01)
            return {"ok": False, "error": f"ended after its time limit of {limit:g}s", "log": log}
        if "error" in response:
            return {"ok": False, "error": response["error"], "log": log}
        wc = Path(request["working_copy"])
        for rel, content in (response.get("files") or {}).items():
            path = wc / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        for call in response.get("tool_calls") or []:
            out = _call_bridge(request, call["name"], call.get("args") or {})
            log += f"\n{call['name']} -> {json.dumps(out)[:200]}"
        return {"ok": True, "result": response.get("result"), "log": log}

    def check_options(self, options: dict[str, Any]) -> list[str]:
        agent = options.get("agent")
        if self.agents and agent is not None and agent not in self.agents:
            return [f"no agent named {agent!r}"]
        return []

    def cancel(self, run_id: str) -> None:
        with self._lock:
            self._cancelled.add(run_id)


def _call_bridge(request: dict[str, Any], name: str, args: dict[str, Any]) -> Any:
    bridge = request.get("tool_bridge")
    if not bridge:
        raise RuntimeError("no tool bridge offered to this worker")
    req = urllib.request.Request(
        bridge["url"],
        data=json.dumps({"name": name, "args": args}).encode(),
        headers={"Authorization": f"Bearer {bridge['token']}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def create(settings: dict[str, Any]) -> FakeHarness:
    return FakeHarness(settings)
