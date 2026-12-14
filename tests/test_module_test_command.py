"""A module author runs the contract suites for their module's types together with its own tests."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import yaml

from harness import FAKES_DIR

BUILTIN = Path(__file__).resolve().parents[1] / "src" / "swarm" / "modules" / "builtin"


def _module_test(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "swarm.cli", "module-test", str(path)],
                          capture_output=True, text=True, timeout=300)


def test_a_built_in_module_passes_its_contract_suite_and_its_own_tests():
    proc = _module_test(BUILTIN / "searxng")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "passed" in proc.stdout


def test_a_fake_module_passes_the_same_suite_as_real_ones():
    proc = _module_test(FAKES_DIR / "fake-web-search")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_module_that_breaks_its_contract_fails(tmp_path):
    d = tmp_path / "broken-search"
    d.mkdir()
    (d / "module.yaml").write_text(yaml.safe_dump({
        "name": "broken-search", "version": "0.1.0", "provides": {"web_search": 1}, "entry": "mod.py:create"}))
    (d / "mod.py").write_text(textwrap.dedent("""\
        class M:
            def __init__(self, settings): pass
            def search(self, query, limit): return "not a list"
            def fetch(self, url): return {"url": url, "content": ""}
        def create(settings): return M(settings)
        """))
    proc = _module_test(d)
    assert proc.returncode != 0
    assert "FAILED src/swarm/contracts/test_web_search.py::test_search_returns_titles_urls_and_snippets[broken-search]" in proc.stdout


def test_a_module_with_a_mismatched_contract_is_refused(tmp_path):
    d = tmp_path / "old"
    d.mkdir()
    (d / "module.yaml").write_text(yaml.safe_dump({
        "name": "old", "version": "0.1.0", "provides": {"agent": 3}, "entry": "mod.py:create"}))
    proc = _module_test(d)
    assert proc.returncode == 2 and "contract 3" in proc.stdout
