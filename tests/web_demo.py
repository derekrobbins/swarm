"""Serves the web UI over sample data, to look at by hand. For developers; not a `swarm` command.

    uv run python tests/web_demo.py [port] [token]

It fills a temporary Swarm home through the test driver, with the fake modules, and serves
the UI on the loopback address until interrupted; with a token, behind the sign-in page.
The data has what the pages must show:
two projects, a question with choices, an item that waits on something done outside Swarm,
a stalled item, an item under way, a parent with children, finished items and a long request.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from driver import LEAF, Driver, question  # noqa: E402
from swarm.app import Swarm  # noqa: E402
from swarm.web.server import WebServer  # noqa: E402

PASS = f'"{sys.executable}" -c "pass"'
LONG = (
    "Rework the export command so that it streams rows as they are read instead of holding the "
    "whole table in memory, because the nightly job for the largest customers now runs out of it.\n\n"
    "Keep the column order and the header line exactly as they are: three partners parse the file "
    "by position. Add a --limit option for trying it on a few rows."
)


class _Env:
    """What the driver needs of pytest's monkeypatch."""

    def setenv(self, name: str, value: str) -> None:
        os.environ[name] = value


def fill(h: Driver) -> None:
    h.new(verification=PASS)
    h.script.write(LEAF)
    for text in ("Add a greeting for new users", "Show the version with --version"):
        h.operator_merges(_run(h, h.propose(text)))
        h.run()
    for n in range(1, 8):
        h.cli("reject", h.ref(h.propose(f"Try idea {n} for the splash screen")))
    h.script.write({**LEAF, "grill-arch": [{"result": {"questions": [
        question("Which output format should the export command write by default, given that most "
                 "users pipe it into other tools?", ["plain text", "json", "tab-separated values"]),
    ]}}, {"result": {"questions": []}}]})
    h.script.add("consequential", {"result": {"consequential": True, "consequential_reason": "partners parse this file"}})
    _run(h, h.propose(LONG))

    h.new("billing-service", verification=PASS)
    h.script.write(LEAF)
    _run(h, h.propose("Send a receipt email after each successful payment", project="billing-service"))
    h.script.write({})
    _run(h, h.propose("Migrate invoices to the new tax table", project="billing-service"))
    under_way = h.propose("Round totals to the currency's smallest unit", project="billing-service")
    swarm = Swarm()
    swarm.db.claim(swarm.item_row(h.ref(under_way, "billing-service"))["id"], "a worker")
    swarm.close()


def _run(h: Driver, number: int) -> int:
    h.run()
    return number


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8391
    with tempfile.TemporaryDirectory() as tmp:
        h = Driver(Path(tmp).resolve(), _Env())
        swarm = Swarm()
        server = WebServer(swarm, "127.0.0.1", port, sys.argv[2] if len(sys.argv) > 2 else None)
        server.start()  # before the data, so that the activity feed has its lines
        try:
            fill(h)
            print(f"Web UI over sample data: {server.url}/", flush=True)
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
        finally:
            server.close()
            swarm.close()


if __name__ == "__main__":
    main()
