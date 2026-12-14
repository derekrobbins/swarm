"""The environment a worker process or the verification command starts with.

Workers never hold the operator's credentials, so they get an allow-list of the operator's
variables rather than all of them: enough to find programs, a home, a locale and a temporary
directory, plus any names the configuration's `worker_environment` adds.
"""

from __future__ import annotations

import os

ALLOWED = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TZ", "TMPDIR", "TEMP", "TMP", "LANG", "LANGUAGE",
    # Windows needs these to start most programs.
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)


def worker_environment(extra: list[str]) -> dict[str, str]:
    names = {*ALLOWED, *extra}
    return {k: v for k, v in os.environ.items() if k in names or k.startswith("LC_")}
