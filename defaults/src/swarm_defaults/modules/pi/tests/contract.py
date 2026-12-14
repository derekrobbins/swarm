import shutil
import sys
from pathlib import Path
from typing import Any

from swarm.modules.loader import load_module

HERE = Path(__file__).resolve().parent
# The recorded stream each scenario replays.
STREAMS = {"report": "report", "failure": "failure", "no_report": "no_report", "hang": "hang",
           "tool_call": "tool_call", "worker_process": "report"}


def stand_in(stream: Path, node: str | None = None, agents: Path | None = None):
    """The Pi module, starting the stand-in that replays stream instead of Pi. With node,
    a tool call in the stream is made by the module's own extension. agents is the
    directory its agents are read from."""
    extra = ["--stand-in-stream", str(stream), *(["--stand-in-node", node] if node else [])]
    settings: dict[str, Any] = {"command": [sys.executable, str(HERE / "stand_in_pi.py")], "extra_args": extra}
    if agents is not None:
        settings["agents"] = str(agents)
    return load_module(HERE.parent, settings)


def arrange(module_type, scenario, tmp_path):
    if scenario not in STREAMS:
        return None
    node = shutil.which("node") if scenario == "tool_call" else None
    if scenario == "tool_call" and node is None:
        return None  # the extension is JavaScript; without Node there is nothing to run it
    stream = tmp_path / f"{scenario}.jsonl"
    shutil.copy(HERE / "streams" / f"{STREAMS[scenario]}.jsonl", stream)
    # Every agent an option may name in the contract suite.
    agents = tmp_path / "pi-agents"
    agents.mkdir(exist_ok=True)
    (agents / "x.md").write_text("---\ndescription: The contract suite's agent.\n---\nYou answer questions.\n", encoding="utf-8")
    return stand_in(stream, node, agents)
