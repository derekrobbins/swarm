"""GitHub: Code Hosting through the REST API and git push, Issue Tracking through issues, and
Project Management through a Projects board. Mirroring is outward only.

Every authenticated action happens here, in the orchestrator: workers never hold the token.
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx


class GitHubError(RuntimeError):
    pass


class GitHub:
    def __init__(self, settings: dict[str, Any]):
        self.owner = settings["owner"]
        self.owner_type = settings.get("owner_type") or "user"
        self._token_source = settings.get("token")
        self._token: str | None = None
        self.private = settings.get("private", True)
        self.project_number = settings.get("project_number")
        self.status_field = settings.get("status_field") or "Status"
        self.api_url = (settings.get("api_url") or "https://api.github.com").rstrip("/")
        self.remote_url = settings.get("remote_url") or "https://github.com/{owner}/{name}.git"
        self._project: dict[str, Any] | None = None

    # Plumbing

    def token(self) -> str:
        if self._token is None:
            source = self._token_source
            if isinstance(source, str) and source:
                self._token = source
            elif isinstance(source, dict) and source.get("login") == "gh":
                proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
                if proc.returncode != 0 or not proc.stdout.strip():
                    raise GitHubError("could not get a token from the gh login; run `gh auth login`")
                self._token = proc.stdout.strip()
            else:
                raise GitHubError("no GitHub token: set token to {env: NAME} or {login: gh} in the profile")
        return self._token

    def _api(self, method: str, path: str, body: Any = None, ok: tuple[int, ...] = (200, 201)) -> httpx.Response:
        resp = httpx.request(method, self.api_url + path, json=body, timeout=30, headers={
            "Authorization": f"Bearer {self.token()}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        if resp.status_code not in ok:
            raise GitHubError(f"GitHub {method} {path} returned {resp.status_code}: {resp.text[:300]}")
        return resp

    def _graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        data = self._api("POST", "/graphql", {"query": query, "variables": variables}).json()
        if data.get("errors"):
            raise GitHubError(f"GitHub GraphQL error: {data['errors']}")
        return data["data"]

    @staticmethod
    def _name(repository: str) -> str:
        """The GitHub repository name: as published, else the folder's name."""
        out = subprocess.run(["git", "config", "--get", "swarm.githubName"], cwd=repository, capture_output=True, text=True)
        return out.stdout.strip() or Path(repository).name

    def _api_path(self, repository: str) -> str:
        return f"/repos/{self.owner}/{self._name(repository)}"

    # Code Hosting

    def publish(self, repository: str, name: str) -> dict[str, Any]:
        path = "/user/repos" if self.owner_type == "user" else f"/orgs/{self.owner}/repos"
        resp = self._api("POST", path, {"name": name, "private": bool(self.private)}, ok=(201, 422))
        url = resp.json().get("html_url") if resp.status_code == 201 else None
        subprocess.run(["git", "config", "swarm.githubName", name], cwd=repository, check=True, capture_output=True)
        self.push(repository, self._default_branch(repository))
        return {"url": url or f"https://github.com/{self.owner}/{name}"}

    @staticmethod
    def _default_branch(repository: str) -> str:
        out = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=repository, capture_output=True, text=True)
        return out.stdout.strip() or "main"

    def push(self, repository: str, branch: str) -> None:
        url = self.remote_url.format(owner=self.owner, name=self._name(repository))
        basic = base64.b64encode(f"x-access-token:{self.token()}".encode()).decode()
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "http.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}
        proc = subprocess.run(["git", "push", "--quiet", url, f"refs/heads/{branch}:refs/heads/{branch}"],
                              cwd=repository, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise GitHubError(f"push of {branch} failed: {proc.stderr.strip()[:300]}")

    def open_pull_request(self, repository: str, branch: str, base: str, title: str, body: str) -> dict[str, Any]:
        pr = self._api("POST", f"{self._api_path(repository)}/pulls", {"title": title, "head": branch, "base": base, "body": body}).json()
        return {"id": str(pr["number"]), "url": pr["html_url"]}

    def update_pull_request(self, repository: str, pr_id: str, title: str, body: str) -> None:
        self._api("PATCH", f"{self._api_path(repository)}/pulls/{pr_id}", {"title": title, "body": body})

    def is_merged(self, repository: str, pr_id: str) -> bool:
        return bool(self._api("GET", f"{self._api_path(repository)}/pulls/{pr_id}").json().get("merged"))

    # Issue Tracking

    @staticmethod
    def _issue_body(item: dict[str, Any]) -> str:
        lines = [item["request"], "", f"State: {item['state']} · Kind: {item.get('kind') or '-'} · Impact: {item.get('impact') or '-'}"]
        if item.get("stalled"):
            lines.append(f"Stalled: {item.get('stalled_reason')}")
        lines += ["", f"Mirrored from Swarm item {item['project']}#{item['number']}. Changes made here do not change the item."]
        return "\n".join(lines)

    def mirror_issue(self, repository: str, item: dict[str, Any], external_id: str | None) -> dict[str, Any]:
        body = {"title": item["title"], "body": self._issue_body(item)}
        if external_id is None:
            issue = self._api("POST", f"{self._api_path(repository)}/issues", body).json()
            external_id = str(issue["number"])
        body["state"] = "closed" if item.get("finished") else "open"
        self._api("PATCH", f"{self._api_path(repository)}/issues/{external_id}", body)
        return {"external_id": external_id}

    # Project Management

    def _board(self) -> dict[str, Any]:
        if self._project is None:
            if self.project_number is None:
                raise GitHubError("set project_number in the github profile to mirror items onto a board")
            owner_field = "user" if self.owner_type == "user" else "organization"
            query = f"""query($login: String!, $number: Int!) {{ {owner_field}(login: $login) {{ projectV2(number: $number) {{
                id field(name: "{self.status_field}") {{ ... on ProjectV2SingleSelectField {{ id options {{ id name }} }} }} }} }} }}"""
            data = self._graphql(query, {"login": self.owner, "number": int(self.project_number)})
            project = data[owner_field]["projectV2"]
            field = project.get("field") or {}
            self._project = {"id": project["id"], "field": field.get("id"),
                             "options": {o["name"].lower(): o["id"] for o in field.get("options") or []}}
        return self._project

    def mirror_card(self, repository: str, item: dict[str, Any], columns: list[str], external_id: str | None) -> dict[str, Any]:
        board = self._board()
        if external_id is None:
            data = self._graphql(
                "mutation($p: ID!, $t: String!, $b: String!) { addProjectV2DraftIssue(input: {projectId: $p, title: $t, body: $b}) { projectItem { id } } }",
                {"p": board["id"], "t": f"{item['project']}#{item['number']} {item['title']}", "b": self._issue_body(item)},
            )
            external_id = data["addProjectV2DraftIssue"]["projectItem"]["id"]
        option = board["options"].get(str(item["state"]).lower())
        if board["field"] and option:
            self._graphql(
                "mutation($p: ID!, $i: ID!, $f: ID!, $o: String!) { updateProjectV2ItemFieldValue(input: "
                "{projectId: $p, itemId: $i, fieldId: $f, value: {singleSelectOptionId: $o}}) { projectV2Item { id } } }",
                {"p": board["id"], "i": external_id, "f": board["field"], "o": option},
            )
        return {"external_id": str(external_id)}


def create(settings: dict[str, Any]) -> GitHub:
    return GitHub(settings)
