"""The web UI's activity feed: the newest lines `Activity` reported, each with a number.

The server answers each request on its own thread, and `Activity` is not safe to call from
several at once, so every use of it and of the buffer is under one lock.
"""

from __future__ import annotations

import threading
from collections import deque

from swarm.activity import Activity
from swarm.db import Db

KEPT = 200


class Feed:
    def __init__(self, db: Db):
        self._activity = Activity(db)
        self._lines: deque[tuple[int, str]] = deque(maxlen=KEPT)
        self._seq = 0  # the number of the newest line; lines are numbered from 1
        self._lock = threading.Lock()

    def since(self, after: int | None = None) -> tuple[int, list[str]]:
        """What is recorded is added first. Returns the newest number (0 if none yet) and the
        buffered lines numbered above `after`, oldest first; all of them without `after`."""
        with self._lock:
            for line in self._activity.new():
                self._seq += 1
                self._lines.append((self._seq, line))
            return self._seq, [line for seq, line in self._lines if after is None or seq > after]
