"""The wheel ships the web UI's static export, and install.sh builds it before installing."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_wheel_ships_the_static_export_even_though_git_ignores_it():
    conf = tomllib.loads((ROOT / "pyproject.toml").read_text())
    artifacts = conf["tool"]["hatch"]["build"]["targets"]["wheel"]["artifacts"]
    assert "src/swarm/web/static/**" in artifacts


def test_install_builds_the_web_ui_before_installing():
    text = (ROOT / "install.sh").read_text()
    assert text.index("npm ci") < text.index("npm run build") < text.index("\nuv tool install")


def test_install_checks_the_node_version_before_building_the_web_ui():
    text = (ROOT / "install.sh").read_text()
    message = "install.sh: Node.js 22.19+ is required to build the web UI; found"
    assert message in text and text.index(message) < text.index("npm ci")
