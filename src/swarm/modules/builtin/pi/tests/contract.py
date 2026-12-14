import shutil
import sys
from pathlib import Path

from swarm.modules.loader import ModuleDir, load_module
from swarm.modules.manifest import read_manifest

HERE = Path(__file__).resolve().parent
SCENARIOS = {"report", "failure", "no_report", "hang"}


def stand_in(stream: Path):
    """The Pi module, starting the stand-in that replays stream instead of Pi."""
    module_dir = HERE.parent
    md = ModuleDir(path=module_dir, manifest=read_manifest(module_dir), builtin=True)
    return load_module(md, "test", {"command": [sys.executable, str(HERE / "stand_in_pi.py")],
                                    "extra_args": ["--stand-in-stream", str(stream)]})


def arrange(module_type, scenario, tmp_path):
    if scenario not in SCENARIOS:
        return None
    stream = tmp_path / f"{scenario}.jsonl"
    shutil.copy(HERE / "streams" / f"{scenario}.jsonl", stream)
    return stand_in(stream)
