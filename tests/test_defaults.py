"""Skills and modules are found only where the configuration says. Swarm's own code holds
none of them, and knows no default set: a source names a directory by a place in braces or
by an installed package."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from driver import DEFAULT_SET, FAKES_DIR, LEAF, Driver, included_configuration, included_machine
from swarm.config import load_config, source_dirs
from swarm.errors import ConfigError

PASS = f'"{sys.executable}" -c "pass"'
SKILL = "---\nworking_copy: none\ntime_limit: 120\n---\nTriage the request.\n"
DEFAULTS_GONE = "{defaults} is gone; name an installed package's directory as package:<package>/<path>"


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


# Skills and modules


def test_skills_come_only_from_the_sources_the_configuration_names(h):
    h.write_skill(h.project_folder() / "my-skills", "triage", SKILL)
    h.write_project_config({"verification": PASS, "skill_sources": ["{project}/my-skills"]})
    out = h.cli("run", "--until-idle", expect=1)
    assert "uses skill 'classify', which does not exist" in out


def test_modules_come_only_from_the_sources_the_configuration_names(h):
    h.write_central(module_sources=[str(FAKES_DIR)])
    assert "no module named 'git'" in h.cli("run", "--until-idle", expect=1)


def test_a_source_names_a_place_by_its_name_in_braces(tmp_path):
    dirs = source_dirs(["{config_dir}/skills", "{project}/.swarm/skills", "~/elsewhere"],
                       config_dir=tmp_path / "config", project=tmp_path / "app")
    assert dirs == [tmp_path / "config" / "skills", tmp_path / "app" / ".swarm" / "skills", Path.home() / "elsewhere"]


def test_a_source_may_only_name_a_place_that_exists_for_it(tmp_path):
    with pytest.raises(ConfigError, match=r"source '\{nowhere\}/skills' names a place Swarm does not know"):
        source_dirs(["{nowhere}/skills"], config_dir=tmp_path)
    with pytest.raises(ConfigError, match=r"\{project\}"):  # modules are shared by every project
        source_dirs(["{project}/modules"], config_dir=tmp_path)


def test_a_bad_skill_source_is_refused_before_anything_runs(h):
    h.write_project_config({"verification": PASS, "skill_sources": ["{nowhere}/skills"]})
    assert "names a place Swarm does not know" in h.cli("run", "--until-idle", expect=1)


def test_a_module_source_may_name_an_installed_packages_directory(h):
    assert source_dirs(["package:swarm_defaults/modules", "package:swarm.testing/modules", "package:swarm_defaults"]) == [
        DEFAULT_SET / "modules", FAKES_DIR, DEFAULT_SET]
    h.write_central(module_sources=["package:swarm_defaults/modules", "package:swarm.testing/modules"])
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.path(item)[-1] == "merge"


def test_a_source_naming_an_unknown_package_is_refused(h):
    with pytest.raises(ConfigError, match="no installed package 'no_such_package'"):
        source_dirs(["package:no_such_package/modules"])
    h.write_central(module_sources=["package:no_such_package/modules"])
    assert "no installed package 'no_such_package'" in h.cli("run", "--until-idle", expect=1)
    with pytest.raises(ConfigError, match=r"source 'package:/modules': no installed package ''"):
        source_dirs(["package:/modules"])
    with pytest.raises(ConfigError, match=r"source 'package:.x/y': no installed package '.x'"):
        source_dirs(["package:.x/y"])
    h.write_central(module_sources=["package:.x/y"])
    out = h.cli("run", "--until-idle", expect=1)
    assert "no installed package '.x'" in out and "Traceback" not in out


def test_a_package_source_must_name_a_package_installed_as_a_directory(tmp_path, monkeypatch):
    (tmp_path / "single_file_module.py").write_text("")
    (tmp_path / "namespace_package").mkdir()
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in ("single_file_module", "namespace_package"):
        with pytest.raises(ConfigError, match=rf"source 'package:{name}/x': {name!r} is not a package installed as a directory"):
            source_dirs([f"package:{name}/x"])


def test_a_package_source_stays_inside_its_package(tmp_path):
    for source in ("package:swarm_defaults/../..", "package:swarm_defaults/modules/../../x", f"package:swarm_defaults/{tmp_path}"):
        with pytest.raises(ConfigError, match=rf"source {source!r}: a package's path stays inside it"):
            source_dirs([source])


def test_a_package_source_must_name_a_directory_the_package_has():
    with pytest.raises(ConfigError, match=r"source 'package:swarm_defaults/nowhere': package 'swarm_defaults' has no directory 'nowhere'"):
        source_dirs(["package:swarm_defaults/nowhere"])
    with pytest.raises(ConfigError, match=r"has no directory 'config/config.yaml'"):
        source_dirs(["package:swarm_defaults/config/config.yaml"])


def test_the_defaults_placeholder_is_refused_with_what_replaced_it(h, tmp_path):
    with pytest.raises(ConfigError) as e:
        source_dirs(["{defaults}/skills"], config_dir=tmp_path)
    assert DEFAULTS_GONE in str(e.value)
    h.write_central(module_sources=["{defaults}/modules", str(FAKES_DIR)])
    assert DEFAULTS_GONE in h.cli("status", expect=1)
    h.write_central(module_sources=["package:swarm_defaults/modules", str(FAKES_DIR)])
    h.write_project_config({"verification": PASS, "skill_sources": ["{defaults}/skills", "{config_dir}/skills"]})
    assert DEFAULTS_GONE in h.cli("run", "--until-idle", expect=1)


# Settings for one platform


def _central(tmp_path: Path, **settings) -> Path:
    """A central configuration file: the included one, with `settings` in place of its own."""
    central = tmp_path / "config.yaml"
    central.write_text(yaml.safe_dump({**included_configuration(), **settings}))
    (tmp_path / "machine.yaml").write_text(yaml.safe_dump(included_machine()))
    return central


def test_a_configuration_can_say_what_differs_on_one_platform(tmp_path, monkeypatch):
    central = _central(tmp_path, platforms={"plan9": {"verification": "mk test"}, "amiga": {"verification": "never"}})
    monkeypatch.setattr(sys, "platform", "plan9")
    assert load_config(central).verification == "mk test"
    monkeypatch.setattr(sys, "platform", "win32")
    assert load_config(central).verification is None


def test_a_state_machine_can_say_what_differs_on_one_platform(tmp_path, monkeypatch):
    central = _central(tmp_path)
    machine = {**included_machine(), "platforms": {"plan9": {"states": {"classify": {"visit_limit": 2}}}}}
    (tmp_path / "machine.yaml").write_text(yaml.safe_dump(machine))
    monkeypatch.setattr(sys, "platform", "plan9")
    assert load_config(central).states["classify"].visit_limit == 2
    monkeypatch.setattr(sys, "platform", "win32")
    assert load_config(central).states["classify"].visit_limit is None


def test_a_relative_central_path_finds_the_state_machine_beside_it(tmp_path, monkeypatch):
    central = _central(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    assert load_config(Path(tmp_path.name) / central.name).states


def test_what_a_project_says_outranks_the_central_configurations_platform_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    central = _central(tmp_path)
    project = tmp_path / "app"
    assert load_config(central, project).module_choice("sandbox") is not None
    (project / ".swarm").mkdir(parents=True)
    (project / ".swarm" / "config.yaml").write_text(yaml.safe_dump({"modules": {"sandbox": None}}))
    assert load_config(central, project).module_choice("sandbox") is None


def test_by_default_harness_workers_are_confined_on_linux_and_nowhere_else(tmp_path, monkeypatch):
    central = _central(tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    choice = load_config(central).module_choice("sandbox")
    assert choice is not None and choice.module == "bubblewrap"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert load_config(central).module_choice("sandbox") is None


def test_a_project_cannot_set_central_settings_as_platform_settings(h):
    h.write_project_config({"platforms": {sys.platform: {"module_sources": ["/tmp/evil"]}}})
    assert "may only be set in the central configuration" in h.cli("run", "--until-idle", expect=1)
