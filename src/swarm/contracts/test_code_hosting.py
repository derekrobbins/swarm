"""Contract suite for the Code Hosting module type. contract.py arranges "default"."""

from __future__ import annotations

import os
import subprocess

import pytest

MODULE_TYPE = "code_hosting"


def _repo(tmp_path):
    repo = tmp_path / "repo"
    env = {**os.environ, "GIT_AUTHOR_NAME": "c", "GIT_AUTHOR_EMAIL": "c@x", "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_EMAIL": "c@x"}
    for args in (["init", "-q", "-b", "main", str(repo)], ["-C", str(repo), "commit", "-q", "--allow-empty", "-m", "init"],
                 ["-C", str(repo), "branch", "swarm/1"]):
        subprocess.run(["git", *args], check=True, env=env, capture_output=True)
    return str(repo)


def test_a_repository_is_published_and_a_branch_proposed_as_a_pull_request(subject, tmp_path):
    hosting = subject.make("default")
    repo = _repo(tmp_path)
    assert isinstance(hosting.publish(repo, "contract")["url"], str)
    hosting.push(repo, "main")
    hosting.push(repo, "swarm/1")
    pr = hosting.open_pull_request(repo, "swarm/1", "main", "Title", "Body")
    assert isinstance(pr["id"], str) and isinstance(pr["url"], str)
    assert hosting.is_merged(repo, pr["id"]) is False
    hosting.update_pull_request(repo, pr["id"], "New title", "New body")


def test_asking_about_an_unknown_pull_request_raises(subject, tmp_path):
    hosting = subject.make("default")
    repo = _repo(tmp_path)
    hosting.publish(repo, "contract")
    with pytest.raises(Exception):
        hosting.is_merged(repo, "99999")
