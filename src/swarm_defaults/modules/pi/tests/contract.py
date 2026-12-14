import shutil
import sys
from pathlib import Path

from swarm.modules.loader import load_module

HERE = Path(__file__).resolve().parent
# The recorded stream each scenario replays.
STREAMS = {"report": "report", "failure": "failure", "no_report": "no_report", "hang": "hang",
           "tool_call": "tool_call", "worker_process": "report"}


def stand_in(stream: Path, node: str | None = None):
    """The Pi module, starting the stand-in that replays stream instead of Pi. With node,
    a tool call in the stream is made by the module's own extension."""
    extra = ["--stand-in-stream", str(stream), *(["--stand-in-node", node] if node else [])]
    return load_module(HERE.parent, {"command": [sys.executable, str(HERE / "stand_in_pi.py")], "extra_args": extra})


def arrange(module_type, scenario, tmp_path):
    if scenario not in STREAMS:
        return None
    node = shutil.which("node") if scenario == "tool_call" else None
    if scenario == "tool_call" and node is None:
        return None  # the extension is JavaScript; without Node there is nothing to run it
    stream = tmp_path / f"{scenario}.jsonl"
    shutil.copy(HERE / "streams" / f"{STREAMS[scenario]}.jsonl", stream)
    return stand_in(stream, node)
