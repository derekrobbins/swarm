"""Contract suite for the Web Search module type.

A module's contract.py arranges "default": the web has one page,
https://example.test/contract, whose text includes "Swarm contract page", and a search for
"contract" finds it. contract.py may return (module, base_url) when the page lives
elsewhere; the suite then uses base_url + "/contract".
"""

from __future__ import annotations

import pytest

MODULE_TYPE = "web_search"


def _made(subject):
    made = subject.make("default")
    return made if isinstance(made, tuple) else (made, "https://example.test")


def test_search_returns_titles_urls_and_snippets(subject):
    web, base = _made(subject)
    results = web.search("contract", 5)
    assert isinstance(results, list) and results
    assert all(set(r) >= {"title", "url", "snippet"} for r in results)
    assert any(r["url"] == f"{base}/contract" for r in results)


def test_fetch_returns_the_page_as_text(subject):
    web, base = _made(subject)
    page = web.fetch(f"{base}/contract")
    assert page["url"] == f"{base}/contract"
    assert isinstance(page["content"], str) and "Swarm contract page" in page["content"]


def test_fetching_a_missing_page_raises(subject):
    web, base = _made(subject)
    with pytest.raises(Exception):
        web.fetch(f"{base}/missing")
