"""The web UI's static export: finding a request's file inside it, and hashing its inline scripts."""

from __future__ import annotations

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".map": "application/json",
}
SCRIPT_TYPES = ("", "text/javascript", "module")


class _Scripts(HTMLParser):
    """The text of each inline script a browser would run."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []
        self._text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = dict(attrs)
        if tag == "script" and "src" not in names and (names.get("type") or "").lower() in SCRIPT_TYPES:
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._text is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._text is not None:
            self.found.append("".join(self._text))
            self._text = None


class Export:
    def __init__(self, root: Path):
        self.root = root
        self._hashes: dict[Path, tuple[tuple[int, int], list[str]]] = {}

    def is_built(self) -> bool:
        return (self.root / "index.html").is_file()

    def find(self, url_path: str) -> Path | None:
        """The exported file a request path names, or None. Never a file outside the export."""
        path = unquote(url_path)
        if "\\" in path or "\0" in path or not path.startswith("/"):
            return None
        if path == "/":
            candidates = [self.root / "index.html"]
        else:
            parts = path[1:].split("/")
            if any(part in ("", ".", "..") for part in parts):
                return None
            target = self.root.joinpath(*parts)
            candidates = [target, target.with_name(target.name + ".html")]
        root = self.root.resolve()
        for candidate in candidates:
            if candidate.is_file() and candidate.resolve().is_relative_to(root):
                return candidate
        return None

    def script_hashes(self, file: Path) -> list[str]:
        """A CSP source for each inline script in an exported page, as `'sha256-...'`."""
        stat = file.stat()
        version = (stat.st_mtime_ns, stat.st_size)
        cached = self._hashes.get(file)
        if cached is not None and cached[0] == version:
            return cached[1]
        parser = _Scripts()
        parser.feed(file.read_text(encoding="utf-8"))
        parser.close()
        hashes = [
            "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"
            for text in parser.found
        ]
        self._hashes[file] = (version, hashes)
        return hashes
