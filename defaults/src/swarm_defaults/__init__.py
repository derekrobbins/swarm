"""The default set: an included configuration, the modules it names, and the swarm command.

Swarm's own code never looks for any of this. `main` launches Swarm with this package's
`config/` directory as the included configuration: `swarm init` copies its config.yaml, the
state machine it names (machine.yaml), its skills and its harness's agents into the central
configuration directory, and the operator edits that copy, which from then on is the whole
configuration. Nothing here is read again
after the copy except the modules under `modules/`, which the configuration names by package
as `package:swarm_defaults/modules` so that they can be upgraded in place.
"""

from __future__ import annotations

import importlib.metadata
from pathlib import Path


def main() -> int:
    """The swarm command, with this package's configuration as the one `swarm init` copies."""
    # Imported here, not above, so that finding this package's directories imports nothing else.
    from swarm.cli import main as swarm_main
    from swarm.init import Included

    included = Included(
        config=Path(__file__).resolve().parent / "config",
        name="swarm-defaults",
        version=importlib.metadata.version("swarm-defaults"),
    )
    return swarm_main(included=included)
