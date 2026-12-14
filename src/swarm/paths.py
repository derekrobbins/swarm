"""Where Swarm keeps its central configuration and data on this machine."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs


@dataclass(frozen=True)
class Paths:
    config_dir: Path
    data_dir: Path

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.yaml"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "swarm.db"

    @property
    def working_copies_dir(self) -> Path:
        return self.data_dir / "working-copies"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    def run_dir(self, run_id: int) -> Path:
        """A worker run's scratch directory."""
        return self.runs_dir / str(run_id)

    def ensure(self) -> None:
        for d in (self.config_dir, self.data_dir, self.working_copies_dir, self.runs_dir):
            d.mkdir(parents=True, exist_ok=True)


def default_paths() -> Paths:
    """The platform's standard directories, or $SWARM_HOME/{config,data} when set."""
    home = os.environ.get("SWARM_HOME")
    if home:
        root = Path(home)
        return Paths(config_dir=root / "config", data_dir=root / "data")
    return Paths(
        config_dir=Path(platformdirs.user_config_dir("swarm", appauthor=False)),
        data_dir=Path(platformdirs.user_data_dir("swarm", appauthor=False)),
    )
