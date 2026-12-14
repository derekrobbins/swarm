"""Stands in for Pi: records how it was started, then replays a recorded event stream.

Started as `stand_in_pi.py --stand-in-stream FILE <pi arguments>`. It writes its
arguments, working directory and Swarm environment to FILE.argv.json. In the stream, a
line {"type": "__hang__"} makes it wait forever, and {"type": "__exit__", "code": N} makes
it exit with that code.
"""

import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
stream = Path(args[args.index("--stand-in-stream") + 1])
stream.with_suffix(".argv.json").write_text(json.dumps({
    "argv": args, "cwd": os.getcwd(),
    "env": {k: v for k, v in os.environ.items() if k.startswith(("SWARM_", "PI_"))},
    "names": sorted(os.environ),
}))
for line in stream.read_text().splitlines():
    event = json.loads(line)
    if event.get("type") == "__hang__":
        while True:
            time.sleep(1)
    if event.get("type") == "__exit__":
        sys.exit(event["code"])
    sys.stdout.write(line + "\n")
    sys.stdout.flush()
