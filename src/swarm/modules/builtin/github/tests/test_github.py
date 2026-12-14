import os
import subprocess
from pathlib import Path

from swarm.testing.siblings import load_sibling

make = load_sibling(__file__, "contract").make

ITEM = {"id": 7, "project": "app", "title": "Add a greeting", "request": "say hello", "kind": "feature",
        "impact": 3, "state": "classify", "stalled": False, "stalled_reason": None, "parent_id": None, "finished": False}


def _repo(tmp_path, name="app"):
    repo = tmp_path / name
    env = {**os.environ, "GIT_AUTHOR_NAME": "c", "GIT_AUTHOR_EMAIL": "c@x", "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_EMAIL": "c@x"}
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "init"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "branch", "swarm/7"], check=True)
    return str(repo)


def test_publishing_creates_the_repository_and_pushes_main(tmp_path):
    gh, fake = make(tmp_path)
    repo = _repo(tmp_path)
    assert gh.publish(repo, "app") == {"url": "https://github.example/o/app"}
    heads = subprocess.run(["git", "ls-remote", "--heads", str(tmp_path / "remotes" / "app.git")], capture_output=True, text=True).stdout
    assert "refs/heads/main" in heads
    assert gh.publish(repo, "app")["url"] == "https://github.com/o/app"  # already exists: fine


def test_the_token_is_sent_to_the_api_and_never_written_into_the_repository(tmp_path):
    gh, fake = make(tmp_path)
    repo = _repo(tmp_path)
    gh.publish(repo, "app")
    gh.push(repo, "swarm/7")
    assert fake.server.requests[0].headers["Authorization"] == "Bearer test-token"
    config = (Path(repo) / ".git" / "config").read_text()
    assert "test-token" not in config


def test_a_pull_request_is_opened_and_its_merge_detected(tmp_path):
    gh, fake = make(tmp_path)
    repo = _repo(tmp_path)
    gh.publish(repo, "app")
    gh.push(repo, "swarm/7")
    pr = gh.open_pull_request(repo, "swarm/7", "main", "Add a greeting", "body")
    assert pr == {"id": "1", "url": "https://github.example/pull/1"}
    assert fake.pulls[1]["head"] == "swarm/7" and fake.pulls[1]["base"] == "main"
    assert gh.is_merged(repo, "1") is False
    fake.pulls[1]["merged"] = True
    assert gh.is_merged(repo, "1") is True


def test_items_become_issues_that_close_when_the_item_finishes(tmp_path):
    gh, fake = make(tmp_path)
    repo = _repo(tmp_path)
    ext = gh.mirror_issue(repo, ITEM, None)["external_id"]
    assert fake.issues[1]["title"] == "Add a greeting" and fake.issues[1]["state"] == "open"
    assert "State: classify" in fake.issues[1]["body"]
    gh.mirror_issue(repo, {**ITEM, "state": "done", "finished": True}, ext)
    assert fake.issues[1]["state"] == "closed" and len(fake.issues) == 1


def test_cards_move_to_the_column_named_after_the_state(tmp_path):
    gh, fake = make(tmp_path)
    repo = _repo(tmp_path)
    ext = gh.mirror_card(repo, ITEM, ["classify", "research"], None)["external_id"]
    assert fake.cards[ext] == "O-classify"
    gh.mirror_card(repo, {**ITEM, "state": "research"}, ["classify", "research"], ext)
    assert fake.cards[ext] == "O-research"
    gh.mirror_card(repo, {**ITEM, "state": "spec"}, ["classify", "research", "spec"], ext)
    assert fake.cards[ext] == "O-research"  # no such column on the board: left where it was
