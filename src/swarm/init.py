"""`swarm init`: copy an included configuration into the central configuration directory,
where it becomes the operator's own, and open it in their editor.

Swarm knows no included configuration of its own. Whatever launches it may hand one over as
an `Included`: a directory holding a config.yaml and the files beside it, such as skills.
"""

from __future__ import annotations

import difflib
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from swarm.config import machine_file, raw_central
from swarm.errors import ConfigError, SwarmError
from swarm.paths import Paths

CONFIG_FILE = "config.yaml"
HEADER_START = "# Copied by swarm init from "
HEADER = HEADER_START + "{name} {version}. This copy is your configuration: edit it here."


@dataclass(frozen=True)
class Included:
    """An included configuration: the directory to copy, and the distribution it came from."""

    config: Path
    name: str
    version: str


def init(paths: Paths, included: Included | None, *, force: bool, open_editor: Callable[[Path], bool]) -> str:
    """Copy the included configuration, unless one is already there and `force` is not given,
    then open the configuration. Returns what to tell the operator."""
    target = paths.config_file
    if target.exists() and not force:
        said = f"{target} already exists; opening it. Use --force to replace it with the included configuration."
    else:
        if included is None:
            raise SwarmError(f"this swarm has no included configuration to copy; write {target} yourself")
        kept = _copy(included, paths.config_dir, force=force)
        said = f"Copied the included configuration ({included.name} {included.version}) to {paths.config_dir}"
        for replaced, backup in kept:
            said += f"\nKept {replaced} as {backup}"
    if not open_editor(target):
        said += f"\nNo editor could be started; your configuration is {target}"
    return said


def _keep(path: Path) -> Path:
    """Copy a file about to be replaced to <name>.bak beside it, over any older one, and return
    where it went."""
    kept = path.with_name(path.name + ".bak")
    try:
        shutil.copyfile(path, kept)
    except OSError as e:
        raise SwarmError(f"could not keep {path} as {kept} before replacing it: {e.strerror or e}") from e
    return kept


def _copy(included: Included, config_dir: Path, *, force: bool) -> list[tuple[Path, Path]]:
    """Write every file of the included tree under config_dir, at the same relative path, and
    return each file it replaced with different content, with where that file was kept.
    A file already there is replaced only with `force`, and kept first as <name>.bak unless it
    is already what would be written; no other file is touched. config.yaml is written last,
    so that it exists only once the copy is complete, and a copy that fails is finished by the
    next `swarm init`."""
    files = _files(included.config)
    config = files.pop(Path(CONFIG_FILE), None)
    kept: list[tuple[Path, Path]] = []
    for rel, source in [*files.items(), *([(Path(CONFIG_FILE), config)] if config else [])]:
        target = config_dir / rel
        if target.is_file() and not force:
            continue
        try:
            content = source.read_bytes()
            if rel == Path(CONFIG_FILE):
                header = HEADER.format(name=included.name, version=included.version)
                content = (header + "\n" + content.decode("utf-8")).encode("utf-8")
            if target.is_file() and target.read_bytes() != content:
                kept.append((target, _keep(target)))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        except OSError as e:
            raise SwarmError(f"could not copy the included configuration to {target}: {e.strerror or e}") from e
    return kept


def _files(root: Path) -> dict[Path, Path]:
    """Every file under root, by its path relative to root."""
    return {p.relative_to(root): p for p in sorted(root.rglob("*")) if p.is_file()}


def diff(paths: Paths, included: Included | None) -> str:
    """What has changed upstream: one unified diff per file of the included tree whose copy
    differs from it, headed by the version the copy came from and the version installed."""
    if included is None:
        raise SwarmError(f"this swarm has no included configuration to compare {paths.config_file} with")
    if not paths.config_file.is_file():
        raise ConfigError(f"no configuration at {paths.config_file}; run `swarm init` to start from the included one")
    copied = paths.config_file.read_text(encoding="utf-8").splitlines(keepends=True)
    recorded = "an unrecorded version"
    if copied and copied[0].startswith(HEADER_START):
        recorded = copied[0].removeprefix(HEADER_START).split(". ", 1)[0]
    lines = [f"copied from {recorded}; installed is {included.name} {included.version}\n"]
    changes = 0
    renamed = _renamed_machine(paths, included)
    for rel, source in _files(included.config).items():
        target = renamed[1] if renamed and rel == renamed[0] else paths.config_dir / rel
        theirs = _lines(source)
        if target.exists():
            ours = _lines(target)
            if rel == Path(CONFIG_FILE) and ours and ours[0].startswith(HEADER_START):
                ours = ours[1:]
        else:
            ours = []
        before = str(target) if target.exists() else "/dev/null"
        hunks = list(difflib.unified_diff(ours, theirs, fromfile=before, tofile=f"{included.name} {included.version}: {rel.as_posix()}"))
        if hunks:
            changes += 1
            lines.extend(line if line.endswith("\n") else line + "\n" for line in hunks)
    if not changes:
        lines.append("The copy matches the included configuration.\n")
    return "".join(lines).rstrip("\n")


def _renamed_machine(paths: Paths, included: Included) -> tuple[Path, Path] | None:
    """When the copy names its state machine somewhere other than where the included
    configuration keeps it: the included machine's path within the included tree, and the
    copy's machine file. None when they match or either cannot be found."""
    try:
        theirs_config = included.config / CONFIG_FILE
        theirs = machine_file(_read_mapping(theirs_config).get("state_machine"), theirs_config)
        ours = machine_file(raw_central(paths.config_file).get("state_machine"), paths.config_file)
        rel = theirs.relative_to(included.config.absolute())
    except (SwarmError, OSError, ValueError, yaml.YAMLError):
        return None
    return None if ours == (paths.config_dir / rel).absolute() else (rel, ours)


def _read_mapping(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)


def editor_command(path: Path) -> list[str]:
    """How to open path: the operator's $VISUAL or $EDITOR, split as a shell would split it,
    else the platform's way of opening a file."""
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if editor:
        if sys.platform == "win32":  # backslashes are path separators; quotes still group
            words = [w[1:-1] if len(w) > 1 and w[0] == w[-1] == '"' else w for w in shlex.split(editor, posix=False)]
        else:
            words = shlex.split(editor)
        return [*words, str(path)]
    if sys.platform == "darwin":
        return ["open", "-t", str(path)]
    if sys.platform == "win32":
        return ["cmd", "/c", "start", "", str(path)]
    return ["xdg-open", str(path)]


def open_in_editor(path: Path) -> bool:
    """Open path in the operator's editor and wait for it. False when it could not start or
    failed."""
    try:
        return subprocess.run(editor_command(path), check=False).returncode == 0
    except (OSError, ValueError):
        return False
