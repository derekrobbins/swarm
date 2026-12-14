from pathlib import Path

from swarm.modules.loader import load_module


def arrange(module_type, scenario, tmp_path):
    here = Path(__file__).resolve().parents[1]
    module = load_module(here)
    if scenario == "confines" and not module.available():
        return None
    return module
