"""Issue Tracking and Project Management that record mirrored items in a JSON file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class FakeMirror:
    def __init__(self, settings: dict[str, Any]):
        self.path = Path(settings["state"])
        self.fail = bool(settings.get("fail"))

    def _update(self, section: str, item: dict[str, Any], external_id: str | None, extra: dict[str, Any]) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("mirror unavailable")
        state = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        entries = state.setdefault(section, {})
        ext = external_id or f"{section}-{len(entries) + 1}"
        entries[ext] = {"item": item, **extra}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(state, indent=1), encoding="utf-8")
        return {"external_id": ext}

    def mirror_item(self, repo: str, item: dict[str, Any], *args: Any) -> dict[str, Any]:
        # Issue Tracking: (repo, item, external_id); Project Management: (repo, item, columns, external_id)
        if len(args) == 2:
            columns, external_id = args
            return self._update("board", item, external_id, {"column": item["state"], "columns": columns})
        (external_id,) = args
        return self._update("issues", item, external_id, {})


def create(settings: dict[str, Any]) -> FakeMirror:
    return FakeMirror(settings)
