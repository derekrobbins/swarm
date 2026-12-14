from pathlib import Path

from swarm.modules.loader import load_module


def arrange(module_type, scenario, tmp_path):
    here = Path(__file__).resolve().parents[1]
    return load_module(here, {"state": str(tmp_path / "hosting.json")})
