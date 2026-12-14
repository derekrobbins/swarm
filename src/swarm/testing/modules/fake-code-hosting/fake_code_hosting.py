"""Code Hosting that keeps its state in a JSON file. Tests merge a pull request with merge_pull_request()."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class FakeCodeHosting:
    def __init__(self, settings: dict[str, Any]):
        self.path = Path(settings["state"])

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {"published": [], "pushes": [], "pulls": {}}

    def _save(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    def publish(self, repo: str, name: str) -> dict[str, Any]:
        state = self._load()
        state["published"].append({"repo": repo, "name": name})
        self._save(state)
        return {"url": f"https://example.invalid/{name}"}

    def push(self, repo: str, branch: str) -> None:
        state = self._load()
        state["pushes"].append({"repo": repo, "branch": branch})
        self._save(state)

    def open_pull_request(self, repo: str, branch: str, base: str, title: str, body: str) -> dict[str, Any]:
        state = self._load()
        pr_id = str(len(state["pulls"]) + 1)
        state["pulls"][pr_id] = {"repo": repo, "branch": branch, "base": base, "title": title, "body": body, "merged": False}
        self._save(state)
        return {"id": pr_id, "url": f"https://example.invalid/pull/{pr_id}"}

    def update_pull_request(self, repo: str, pr_id: str, title: str, body: str) -> None:
        state = self._load()
        state["pulls"][pr_id].update(title=title, body=body)
        self._save(state)

    def is_merged(self, repo: str, pr_id: str) -> bool:
        pr = self._load()["pulls"].get(pr_id)
        if pr is None:
            raise LookupError(f"no pull request {pr_id}")
        return bool(pr["merged"])


def merge_pull_request(state_file: str | Path, pr_id: str) -> None:
    path = Path(state_file)
    state = json.loads(path.read_text(encoding="utf-8"))
    state["pulls"][pr_id]["merged"] = True
    path.write_text(json.dumps(state, indent=1), encoding="utf-8")


def create(settings: dict[str, Any]) -> FakeCodeHosting:
    return FakeCodeHosting(settings)
