"""A command prefix that reports how a worker process was started, then starts it.

Used as `[python, probe.py, REPORT, "--"]` in front of a worker's command, it writes the
environment and working directory it was started with to REPORT as JSON, then runs the
command after "--" and exits as it does. A contract suite uses it to see what a module's
worker process is really given.
"""

import json
import os
import subprocess
import sys


def prefix(report: str) -> list[str]:
    return [sys.executable, os.path.abspath(__file__), report, "--"]


if __name__ == "__main__":
    args = sys.argv[1:]
    with open(args[0], "w", encoding="utf-8") as f:
        json.dump({"environment": dict(os.environ), "cwd": os.getcwd()}, f)
    sys.exit(subprocess.run(args[args.index("--") + 1:]).returncode)
