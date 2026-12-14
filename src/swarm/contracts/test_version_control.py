"""Contract suite for the Version Control module type."""

from __future__ import annotations

from pathlib import Path

MODULE_TYPE = "version_control"


def _repo(subject, tmp_path: Path):
    vc = subject.make()
    repo = tmp_path / "repo"
    main = vc.create_repository(str(repo))["main_branch"]
    return vc, str(repo), main


def _write_and_commit(vc, wc: Path, files: dict[str, str], message: str = "change"):
    for name, content in files.items():
        p = wc / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return vc.commit(str(wc), message)


def test_creates_a_repository_with_a_main_branch(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    assert isinstance(main, str) and main
    assert vc.branch_exists(repo, main)
    assert vc.head(repo, main)


def test_branches_are_created_and_deleted(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    vc.create_branch(repo, "swarm/1", main)
    assert vc.branch_exists(repo, "swarm/1")
    vc.delete_branch(repo, "swarm/1")
    assert not vc.branch_exists(repo, "swarm/1")


def test_a_branch_working_copy_commits_to_its_branch(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    vc.create_branch(repo, "work", main)
    wc = tmp_path / "wc"
    vc.create_working_copy(repo, str(wc), "work", True)
    sha = _write_and_commit(vc, wc, {"a.txt": "hello\n"})["commit"]
    assert sha and vc.head(repo, "work") == sha
    assert vc.head(repo, main) != sha
    assert vc.changed_paths(repo, main, "work") == ["a.txt"]
    assert "hello" in vc.diff(repo, main, "work")


def test_commit_with_no_changes_returns_none(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    wc = tmp_path / "wc"
    vc.create_working_copy(repo, str(wc), main, False)
    assert vc.commit(str(wc), "nothing")["commit"] is None


def test_uncommitted_paths_lists_new_and_changed_files(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    wc = tmp_path / "wc"
    vc.create_working_copy(repo, str(wc), main, False)
    (wc / ".swarm").mkdir()
    (wc / ".swarm" / "config.yaml").write_text("x: 1\n", encoding="utf-8")
    assert vc.uncommitted_paths(str(wc)) == [".swarm/config.yaml"]


def test_working_copies_are_listed_and_removed(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    wc = tmp_path / "wc"
    vc.create_working_copy(repo, str(wc), main, False)
    assert any(Path(p).resolve() == wc.resolve() for p in vc.list_working_copies(repo))
    vc.remove_working_copy(repo, str(wc))
    assert not wc.exists()
    assert vc.list_working_copies(repo) == []


def test_merge_brings_a_branch_into_another(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    vc.create_branch(repo, "integration", main)
    vc.create_branch(repo, "leaf", "integration")
    wc = tmp_path / "wc"
    vc.create_working_copy(repo, str(wc), "leaf", True)
    _write_and_commit(vc, wc, {"a.txt": "leaf\n"})
    vc.remove_working_copy(repo, str(wc))
    assert not vc.is_merged(repo, "leaf", "integration")
    result = vc.merge(repo, "leaf", "integration", str(tmp_path / "scratch"), "Merge leaf")
    assert result == {"merged": True, "conflicts": []}
    assert vc.is_merged(repo, "leaf", "integration")
    assert not vc.is_merged(repo, "integration", main)


def test_conflicting_merge_reports_paths_and_leaves_target_unchanged(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    vc.create_branch(repo, "integration", main)
    vc.create_branch(repo, "one", "integration")
    vc.create_branch(repo, "two", "integration")
    for branch, text in (("one", "first\n"), ("two", "second\n")):
        wc = tmp_path / f"wc-{branch}"
        vc.create_working_copy(repo, str(wc), branch, True)
        _write_and_commit(vc, wc, {"same.txt": text})
        vc.remove_working_copy(repo, str(wc))
    assert vc.merge(repo, "one", "integration", str(tmp_path / "s1"), "m")["merged"]
    before = vc.head(repo, "integration")
    result = vc.merge(repo, "two", "integration", str(tmp_path / "s2"), "m")
    assert result == {"merged": False, "conflicts": ["same.txt"]}
    assert vc.head(repo, "integration") == before
    assert not (tmp_path / "s2").exists()


def test_is_merged_is_false_for_a_missing_branch(subject, tmp_path):
    vc, repo, main = _repo(subject, tmp_path)
    assert not vc.is_merged(repo, "nope", main)
