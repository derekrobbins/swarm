"""Web Search through SearXNG, and page fetching as plain text."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

import httpx

USER_AGENT = "swarm-research/1.0"


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "section", "article", "header", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    lines = [" ".join(line.split()) for line in "".join(p.parts).splitlines()]
    return "\n".join(line for line in lines if line)


class SearXNG:
    def __init__(self, settings: dict[str, Any]):
        self.url = settings["url"].rstrip("/")
        self.timeout = float(settings.get("timeout") or 20)
        self.max_chars = int(settings.get("max_page_chars") or 200_000)

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        resp = httpx.get(f"{self.url}/search", params={"q": query, "format": "json"}, timeout=self.timeout,
                         headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        results = resp.json().get("results") or []
        return [
            {"title": r.get("title") or "", "url": r.get("url") or "", "snippet": r.get("content") or ""}
            for r in results[: max(1, limit)]
        ]

    def fetch(self, url: str) -> dict[str, Any]:
        resp = httpx.get(url, timeout=self.timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        text = html_to_text(resp.text) if "html" in ctype or resp.text.lstrip().startswith("<") else resp.text
        return {"url": url, "content": text[: self.max_chars]}


def create(settings: dict[str, Any]) -> SearXNG:
    return SearXNG(settings)
