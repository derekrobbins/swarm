"""A scripted Model for testing Swarm without a model server. See swarm.testing.script."""

from __future__ import annotations

import time
from typing import Any

from swarm.testing.script import Script


class FakeModel:
    def __init__(self, settings: dict[str, Any]):
        self.script = Script(settings["script"])

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        ctx = request.get("context") or {}
        self.script.record_call({k: v for k, v in request.items() if k != "schema"})
        response = self.script.next(ctx.get("skill", ""), ctx.get("item_id"))
        log = f"fake model called for {ctx.get('skill')}"
        if "delay" in response:
            time.sleep(float(response["delay"]))
        if "raise" in response:
            raise RuntimeError(response["raise"])
        if "hang" in response:
            time.sleep(min(float(response["hang"]), float(request.get("time_limit") or 1) + 0.5))
            return {"ok": False, "error": "timed out", "log": log}
        if "error" in response:
            return {"ok": False, "error": response["error"], "log": log}
        return {"ok": True, "result": response.get("result"), "log": log}


def create(settings: dict[str, Any]) -> FakeModel:
    return FakeModel(settings)
