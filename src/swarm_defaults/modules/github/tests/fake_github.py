"""A stand-in for the parts of the GitHub API the module uses, with recorded state."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from swarm.testing.http import RecordedServer, Request, Response


class FakeGitHub:
    def __init__(self, remotes: Path):
        self.remotes = remotes
        self.repos: list[str] = []
        self.pulls: dict[int, dict[str, Any]] = {}
        self.issues: dict[int, dict[str, Any]] = {}
        self.cards: dict[str, str | None] = {}
        self.card_titles: dict[str, str] = {}
        self.server = RecordedServer({
            ("POST", "/user/repos"): self.create_repo,
            ("POST", "/graphql"): self.graphql,
            ("POST", "*"): self.post,
            ("PATCH", "*"): self.patch,
            ("GET", "*"): self.get,
        })

    @property
    def url(self) -> str:
        return self.server.url

    def create_repo(self, req: Request) -> Response:
        name = req.json()["name"]
        if name in self.repos:
            return Response(422, {"message": "name already exists"})
        self.repos.append(name)
        subprocess.run(["git", "init", "-q", "--bare", str(self.remotes / f"{name}.git")], check=True)
        return Response(201, {"html_url": f"https://github.example/o/{name}"})

    def post(self, req: Request) -> Response:
        if req.path.endswith("/pulls"):
            n = len(self.pulls) + 1
            self.pulls[n] = {**req.json(), "merged": False}
            return Response(201, {"number": n, "html_url": f"https://github.example/pull/{n}"})
        if req.path.endswith("/issues"):
            n = len(self.issues) + 1
            self.issues[n] = req.json()
            return Response(201, {"number": n})
        return Response(404, {})

    def patch(self, req: Request) -> Response:
        kind, n = req.path.split("/")[-2:]
        store = self.pulls if kind == "pulls" else self.issues
        if int(n) not in store:
            return Response(404, {})
        store[int(n)].update(req.json())
        return Response(200, {})

    def get(self, req: Request) -> Response:
        kind, n = req.path.split("/")[-2:]
        if kind == "pulls" and int(n) in self.pulls:
            return Response(200, {"merged": self.pulls[int(n)]["merged"]})
        return Response(404, {"message": "Not Found"})

    def graphql(self, req: Request) -> Response:
        body = req.json()
        q, v = body["query"], body["variables"]
        if "projectV2(number" in q:
            return Response(200, {"data": {"user": {"projectV2": {"id": "P1", "field": {"id": "F1", "options": [
                {"id": "O-classify", "name": "classify"}, {"id": "O-research", "name": "Research"}]}}}}})
        if "addProjectV2DraftIssue" in q:
            item = f"I{len(self.cards) + 1}"
            self.cards[item] = None
            self.card_titles[item] = v["t"]
            return Response(200, {"data": {"addProjectV2DraftIssue": {"projectItem": {"id": item}}}})
        if "updateProjectV2ItemFieldValue" in q:
            self.cards[v["i"]] = v["o"]
            return Response(200, {"data": {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": v["i"]}}}})
        return Response(200, {"errors": [{"message": "unknown query"}]})
