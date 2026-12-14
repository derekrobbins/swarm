"""Model servers as a pool: each takes as many workers at once as its `slots`, so the set of
model servers sets how many workers run at once."""

from __future__ import annotations

import threading

from swarm.config import ModelServer


class ServerPool:
    def __init__(self, servers: dict[str, ModelServer]):
        self._free = {name: s.slots for name, s in servers.items()}
        self._cond = threading.Condition()

    def try_acquire(self, candidates: list[str]) -> str | None:
        with self._cond:
            for name in candidates:
                if self._free.get(name, 0) > 0:
                    self._free[name] -= 1
                    return name
            return None

    def acquire(self, candidates: list[str]) -> str:
        with self._cond:
            while True:
                for name in candidates:
                    if self._free.get(name, 0) > 0:
                        self._free[name] -= 1
                        return name
                self._cond.wait()

    def release(self, name: str) -> None:
        with self._cond:
            self._free[name] = self._free.get(name, 0) + 1
            self._cond.notify_all()

    def any_free(self, candidates: list[str]) -> bool:
        with self._cond:
            return any(self._free.get(n, 0) > 0 for n in candidates)
