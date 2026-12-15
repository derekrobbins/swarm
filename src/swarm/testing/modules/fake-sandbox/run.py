"""Runs the command after "--", ignoring the confinement it was asked for, except that a
program found in a --hide directory cannot be started, as bubblewrap cannot start one under
a hidden home."""

import os
import shutil
import subprocess
import sys

args = sys.argv[1:]
options, command = args[: args.index("--")], args[args.index("--") + 1 :]
hidden = [os.path.realpath(o.removeprefix("--hide=")) for o in options if o.startswith("--hide=")]
program = shutil.which(command[0])
if program is None or any(os.path.realpath(program).startswith(d + os.sep) for d in hidden):
    print(f"fake-sandbox: execvp {command[0]}: No such file or directory", file=sys.stderr)
    sys.exit(1)
sys.exit(subprocess.run(command).returncode)
