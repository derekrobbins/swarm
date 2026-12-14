"""Version Control with the git command line."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

_IDENTITY = {
    "GIT_AUTHOR_NAME": "Swarm",
    "GIT_AUTHOR_EMAIL": "swarm@localhost",
    "GIT_COMMITTER_NAME": "Swarm",
    "GIT_COMMITTER_EMAIL": "swarm@localhost",
}


class GitError(RuntimeError):
    pass


class Git:
    def __init__(self, settings: dict[str, Any]):
        self.binary = settings.get("binary") or "git"
        self.main_branch = settings.get("main_branch") or "main"

    def _git(self, cwd: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, **_IDENTITY, "GIT_TERMINAL_PROMPT": "0"}
        proc = subprocess.run(
            [self.binary, *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc

    def create_repository(self, path: str) -> dict[str, Any]:
        Path(path).mkdir(parents=True, exist_ok=True)
        self._git(path, "init", "-q", "-b", self.main_branch)
        self._git(path, "add", "-A")
        self._git(path, "commit", "-q", "--allow-empty", "-m", "Initial commit")
        return {"main_branch": self.main_branch}

    def create_branch(self, repo: str, branch: str, from_ref: str) -> None:
        self._git(repo, "branch", branch, from_ref)

    def delete_branch(self, repo: str, branch: str) -> None:
        if self.branch_exists(repo, branch):
            self._git(repo, "branch", "-D", branch)

    def branch_exists(self, repo: str, branch: str) -> bool:
        return self._git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode == 0

    def head(self, repo: str, ref: str) -> str:
        return self._git(repo, "rev-parse", ref).stdout.strip()

    def create_working_copy(self, repo: str, path: str, ref: str, on_branch: bool) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        if on_branch:
            self._git(repo, "worktree", "add", "-q", path, ref)
        else:
            self._git(repo, "worktree", "add", "-q", "--detach", path, ref)

    def remove_working_copy(self, repo: str, path: str) -> None:
        self._git(repo, "worktree", "remove", "--force", path, check=False)
        if Path(path).exists():
            shutil.rmtree(path, ignore_errors=True)
        self._git(repo, "worktree", "prune", check=False)

    def list_working_copies(self, repo: str) -> list[str]:
        out = self._git(repo, "worktree", "list", "--porcelain").stdout
        paths = [line[len("worktree "):] for line in out.splitlines() if line.startswith("worktree ")]
        main = os.path.realpath(repo)
        return [p for p in paths if os.path.realpath(p) != main]

    def commit(self, working_copy: str, message: str) -> dict[str, Any]:
        self._git(working_copy, "add", "-A")
        if self._git(working_copy, "diff", "--cached", "--quiet", check=False).returncode == 0:
            return {"commit": None}
        self._git(working_copy, "commit", "-q", "-m", message)
        return {"commit": self.head(working_copy, "HEAD")}

    def changed_paths(self, repo: str, base: str, head: str) -> list[str]:
        out = self._git(repo, "diff", "--name-only", "--no-renames", f"{base}...{head}").stdout
        return [p for p in out.splitlines() if p]

    def uncommitted_paths(self, working_copy: str) -> list[str]:
        out = self._git(working_copy, "status", "--porcelain", "--untracked-files=all", "--no-renames").stdout
        return [line[3:] for line in out.splitlines() if line]

    def diff(self, repo: str, base: str, head: str) -> str:
        return self._git(repo, "diff", f"{base}...{head}").stdout

    def merge(self, repo: str, source: str, target: str, scratch: str, message: str) -> dict[str, Any]:
        self._git(repo, "worktree", "add", "-q", scratch, target)
        try:
            proc = self._git(scratch, "merge", "--no-ff", "-m", message, source, check=False)
            if proc.returncode == 0:
                return {"merged": True, "conflicts": []}
            out = self._git(scratch, "diff", "--name-only", "--diff-filter=U").stdout
            self._git(scratch, "merge", "--abort", check=False)
            conflicts = [p for p in out.splitlines() if p]
            if not conflicts:
                raise GitError(f"merge of {source} into {target} failed: {proc.stderr.strip()}")
            return {"merged": False, "conflicts": conflicts}
        finally:
            self.remove_working_copy(repo, scratch)

    def is_merged(self, repo: str, branch: str, into: str) -> bool:
        if not self.branch_exists(repo, branch):
            return False
        return self._git(repo, "merge-base", "--is-ancestor", branch, into, check=False).returncode == 0


def create(settings: dict[str, Any]) -> Git:
    return Git(settings)
