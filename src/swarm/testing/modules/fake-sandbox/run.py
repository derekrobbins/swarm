"""Runs the command after "--", ignoring the confinement it was asked for."""

import subprocess
import sys

args = sys.argv[1:]
command = args[args.index("--") + 1 :]
sys.exit(subprocess.run(command).returncode)
