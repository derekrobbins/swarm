"""The data that crosses a module type's seam, built once for every test that needs it.

The shapes themselves are defined in swarm.modules.contracts; a contract suite or a module's
own test starts from one of these and changes only what it is about.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from swarm.environment import worker_environment
from swarm.modules.contracts import HarnessRequest, MirroredItem, ModelRequest

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False,
}


def model_request(url: str = "http://127.0.0.1:9/v1", **changes: Any) -> ModelRequest:
    """A Model request asking for {"answer": ...} from the model server at url."""
    request: ModelRequest = {
        "run_id": "1",
        "context": {"skill": "contract", "item_number": 1, "project": "contract", "state": "contract"},
        "instructions": "Answer the question.",
        "inputs": "## request\n\nWhat is the answer?",
        "feedback": None,
        "schema": ANSWER_SCHEMA,
        "time_limit": 10,
        "server": {"url": url, "api_key": None},
        "model": {"id": "contract-model", "context_window": 8192, "thinking": None},
    }
    return {**request, **changes}  # type: ignore[typeddict-item]


def harness_request(tmp_path: Path, **changes: Any) -> HarnessRequest:
    """A Harness request asking for {"answer": ...}, in a working copy under tmp_path whose
    README.md holds the answer."""
    wc = tmp_path / "wc"
    wc.mkdir(exist_ok=True)
    (wc / "README.md").write_text("The answer is 42.\n", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    request: HarnessRequest = {
        **model_request(instructions="Read README.md and report the answer.", time_limit=30.0),
        "tools": ["read_files"],
        "bridged_tools": [],
        "tool_bridge": None,
        "working_copy": str(wc),
        "scratch": str(scratch),
        "command_prefix": [],
        "environment": worker_environment([]),
    }
    return {**request, **changes}  # type: ignore[typeddict-item]


def mirrored_item(**changes: Any) -> MirroredItem:
    """An item as Issue Tracking and Project Management modules are shown it."""
    item: MirroredItem = {
        "number": 1, "project": "contract", "title": "A title", "request": "Do a thing", "kind": "feature",
        "impact": 3, "state": "classify", "stalled": False, "stalled_reason": None, "parent_number": None, "finished": False,
    }
    return {**item, **changes}  # type: ignore[typeddict-item]
