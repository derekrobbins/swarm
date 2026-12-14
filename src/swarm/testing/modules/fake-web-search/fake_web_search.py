"""Web Search over a fixed set of pages, for testing."""

from __future__ import annotations

from typing import Any


class FakeWebSearch:
    def __init__(self, settings: dict[str, Any]):
        self.pages: dict[str, str] = dict(settings.get("pages") or {})

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        words = query.lower().split()
        hits = [
            {"title": url, "url": url, "snippet": text[:200]}
            for url, text in self.pages.items()
            if any(w in text.lower() for w in words)
        ]
        return hits[:limit]

    def fetch(self, url: str) -> dict[str, Any]:
        if url not in self.pages:
            raise LookupError(f"404 {url}")
        return {"url": url, "content": self.pages[url]}


def create(settings: dict[str, Any]) -> FakeWebSearch:
    return FakeWebSearch(settings)
