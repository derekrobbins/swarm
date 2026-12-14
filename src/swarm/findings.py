"""Checking that a finding's quote appears in its source (ADR 0006). No model is involved."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def is_url(source: str) -> bool:
    return source.startswith(("http://", "https://"))


_FILE_SOURCE = re.compile(r"^(?P<path>.+?)(?::(?P<start>\d+)(?:-(?P<end>\d+))?)?$")


def check_quote(
    source: str,
    quote: str,
    repo_root: Path | None,
    fetched: Callable[[str], list[str]],
) -> tuple[bool, str]:
    """Returns (kept, reason)."""
    needle = normalise(quote)
    if not needle:
        return False, "the quote is empty"
    if is_url(source):
        pages = fetched(source)
        if not pages:
            return False, "the page was not fetched during this item's research"
        if any(needle in normalise(p) for p in pages):
            return True, "quote found in the fetched page"
        return False, "quote not found in the fetched page"

    if repo_root is None:
        return False, "no repository to check a file source against"
    m = _FILE_SOURCE.match(source.strip())
    if not m:
        return False, "source is neither a URL nor a file path"
    rel = m["path"].strip()
    root = repo_root.resolve()
    path = (root / rel).resolve()
    if root not in path.parents and path != root:
        return False, "the file is outside the repository"
    if not path.is_file():
        return False, "the file does not exist"
    text = path.read_text(encoding="utf-8", errors="replace")
    if m["start"]:
        lines = text.splitlines()
        start = int(m["start"])
        end = int(m["end"] or start)
        if start < 1 or end < start or start > len(lines):
            return False, "the cited lines are not in the file"
        text = "\n".join(lines[start - 1 : end])
        where = f"lines {start}-{end}"
    else:
        where = "the file"
    if needle in normalise(text):
        return True, f"quote found in {where}"
    return False, f"quote not found in {where}"
