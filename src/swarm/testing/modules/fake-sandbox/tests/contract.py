from pathlib import Path

from swarm.modules.loader import load_module


def arrange(module_type, scenario, tmp_path):
    if scenario == "confines":
        return None  # the fake confines nothing
    here = Path(__file__).resolve().parents[1]
    return load_module(here)
