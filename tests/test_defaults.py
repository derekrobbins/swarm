"""The default skills, modules and configuration are a set beside Swarm, found through
configuration: Swarm's own code holds none of them, and a configuration that names its own
sources gets none of the defaults."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from driver import FAKES_DIR, Driver
from swarm.config import default_configuration, defaults_dir, load_config, source_dirs
from swarm.errors import ConfigError

PASS = f'"{sys.executable}" -c "pass"'
SKILL = "---\nworking_copy: none\ntime_limit: 120\n---\nTriage the request.\n"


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
    dirs = source_dirs(["{defaults}/skills", "{config_dir}/skills", "{project}/.swarm/skills", "~/elsewhere"],
                       config_dir=tmp_path / "config", project=tmp_path / "app")
    assert dirs == [defaults_dir() / "skills", tmp_path / "config" / "skills", tmp_path / "app" / ".swarm" / "skills",
                    Path.home() / "elsewhere"]


def test_a_source_may_only_name_a_place_that_exists_for_it(tmp_path):
    with pytest.raises(ConfigError, match=r"source '\{nowhere\}/skills' names a place Swarm does not know"):
        source_dirs(["{nowhere}/skills"], config_dir=tmp_path)
    with pytest.raises(ConfigError, match=r"\{project\}"):  # modules are shared by every project
        source_dirs(["{project}/modules"], config_dir=tmp_path)


def test_a_bad_skill_source_is_refused_before_anything_runs(h):
    h.write_project_config({"verification": PASS, "skill_sources": ["{nowhere}/skills"]})
    assert "names a place Swarm does not know" in h.cli("run", "--until-idle", expect=1)


# The default configuration


def test_the_whole_default_set_is_replaced_by_naming_another_directory(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    shipped = default_configuration()
    (mine / "config.yaml").write_text(yaml.safe_dump({
        **shipped,
        "skill_sources": ["{defaults}/instructions"],
        "kinds": ["chore"],
        "facts": {"title": {"type": "title"}},
        "commands": {"ask": {"help": "ask something", "create": {"state": "inbox"}}},
        "states": {"inbox": {"skill": "triage", "writes": ["title"], "next": ["closed"], "requires": ["no_kind"]},
                   "closed": {"requires": [{"has_fact": "title"}]}},
    }, sort_keys=False))
    monkeypatch.setenv("SWARM_DEFAULTS", str(mine))
    config = load_config(tmp_path / "no-central-configuration.yaml")
    assert list(config.states) == ["inbox", "closed"] and list(config.commands) == ["ask"]
    assert source_dirs(config.skill_sources) == [mine / "instructions"]


def test_a_directory_of_defaults_without_a_configuration_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DEFAULTS", str(tmp_path))
    with pytest.raises(ConfigError, match="no default configuration"):
        load_config(tmp_path / "config.yaml")


# Settings for one platform


def test_a_configuration_can_say_what_differs_on_one_platform(tmp_path, monkeypatch):
    central = tmp_path / "config.yaml"
    central.write_text(yaml.safe_dump({"platforms": {"plan9": {"verification": "mk test"}, "amiga": {"verification": "never"}}}))
    monkeypatch.setattr(sys, "platform", "plan9")
    assert load_config(central).verification == "mk test"
    monkeypatch.setattr(sys, "platform", "win32")
    assert load_config(central).verification is None


def test_what_a_later_configuration_says_outranks_an_earlier_ones_platform_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    central = tmp_path / "config.yaml"
    assert load_config(central).module_choice("sandbox") is not None
    central.write_text(yaml.safe_dump({"modules": {"sandbox": None}}))
    assert load_config(central).module_choice("sandbox") is None


def test_by_default_harness_workers_are_confined_on_linux_and_nowhere_else(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    choice = load_config(tmp_path / "config.yaml").module_choice("sandbox")
    assert choice is not None and choice.module == "bubblewrap"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert load_config(tmp_path / "config.yaml").module_choice("sandbox") is None


def test_a_project_cannot_set_central_settings_as_platform_settings(h):
    h.write_project_config({"platforms": {sys.platform: {"module_sources": ["/tmp/evil"]}}})
    assert "may only be set in the central configuration" in h.cli("run", "--until-idle", expect=1)
