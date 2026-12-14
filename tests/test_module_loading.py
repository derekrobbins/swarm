"""Loading a Swarm module from its directory: what it is given, and everything that is refused
before any of its code runs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

import bench
from driver import DEFAULT_SET
from swarm.errors import ModuleError
from swarm.modules.loader import discover, load_module
from swarm.modules.registry import ModuleLibrary, ProjectModules

# The module under test is its own resolved settings, so a test can see what it was given.
CODE = "def create(settings):\n    return dict(settings)\n"

SETTINGS = {
    "greeting": {"type": "string", "default": "hello"},
    "times": {"type": "integer", "default": 1},
    "token": {"type": "secret"},
    "owner": {"type": "string", "required": True},
}


def write_module(root: Path, name: str = "sample", code: str | None = CODE, entry: str = "sample.py:create",
                 **manifest: Any) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    data = {"name": name, "version": "1.0.0", "provides": {"web_search": 1}, "entry": entry, "settings": SETTINGS, **manifest}
    (directory / "module.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    if code is not None:
        (directory / "sample.py").write_text(code, encoding="utf-8")
    return directory


def test_a_module_is_given_its_profile_with_defaults_applied_and_secrets_resolved(tmp_path):
    directory = write_module(tmp_path)
    settings = load_module(directory, {"owner": "me", "token": {"env": "SAMPLE_TOKEN"}}, environ={"SAMPLE_TOKEN": "s3cret"})
    assert settings == {"greeting": "hello", "times": 1, "token": "s3cret", "owner": "me"}


def test_a_secret_from_an_existing_login_is_left_for_the_module_to_fetch(tmp_path):
    settings = load_module(write_module(tmp_path), {"owner": "me", "token": {"login": "gh"}}, environ={})
    assert settings["token"] == {"login": "gh"}


def test_a_secret_whose_variable_is_not_set_is_given_as_nothing(tmp_path):
    settings = load_module(write_module(tmp_path), {"owner": "me", "token": {"env": "SAMPLE_TOKEN"}}, environ={})
    assert settings["token"] is None


@pytest.mark.parametrize("profile, message", [
    ({"owner": "me", "colour": "red"}, "unknown settings colour"),
    ({}, "missing required setting 'owner'"),
    ({"owner": 3}, "setting 'owner' must be string"),
    ({"owner": "me", "times": "twice"}, "setting 'times' must be integer"),
    ({"owner": "me", "times": True}, "setting 'times' must be integer"),
    ({"owner": "me", "token": "ghp_the_value_itself"}, "setting 'token' is a secret"),
])
def test_a_profile_the_manifest_does_not_allow_is_refused(tmp_path, profile, message):
    with pytest.raises(ModuleError) as e:
        load_module(write_module(tmp_path), profile, profile_name="work")
    assert message in str(e.value) and "profile 'work' of module 'sample'" in str(e.value)


@pytest.mark.parametrize("changes, message", [
    ({"provides": {"web_search": 2}}, "implements web_search contract 2, but this Swarm speaks contract 1"),
    ({"requires": ["a-package-nobody-has-installed>=1"]}, "needs packages that are not installed: a-package-nobody-has-installed>=1"),
    ({"code": None}, "entry file"),
    ({"entry": "sample.py:build"}, "has no build"),
])
def test_a_module_that_cannot_run_here_is_refused(tmp_path, changes, message):
    with pytest.raises(ModuleError, match=message):
        load_module(write_module(tmp_path, **changes), {"owner": "me"})


def test_a_refused_module_runs_none_of_its_code(tmp_path):
    marker = tmp_path / "ran"
    code = f"open({str(marker)!r}, 'w').close()\n{CODE}"
    with pytest.raises(ModuleError):
        load_module(write_module(tmp_path, code=code), {"owner": "me", "colour": "red"})
    assert not marker.exists()


@pytest.mark.parametrize("manifest, message", [
    ({"name": "Not A Name"}, "module name must be lower case"),
    ({"provides": {"teleport": 1}}, "unknown module types: teleport"),
    ({"provides": {}}, "must provide at least one module type"),
    ({"entry": "create"}, "entry must look like 'file.py:factory'"),
    ({"colour": "red"}, "invalid manifest"),
    ({"options": {"key": {"type": "secret"}}}, "an option is written in a configuration file, so it cannot be a secret: key"),
    ({"options": {"notes": {"type": "path"}}}, "an option is given to the module as written, so it cannot be a path: notes"),
    ({"options": {"agent": {"type": "string", "default": "x"}}},
     "an option is given to the module as written, so it has no default: agent"),
])
def test_a_manifest_that_is_not_in_the_standard_format_is_refused(tmp_path, manifest, message):
    directory = write_module(tmp_path)
    data = yaml.safe_load((directory / "module.yaml").read_text())
    (directory / "module.yaml").write_text(yaml.safe_dump({**data, **manifest}))
    with pytest.raises(ModuleError, match=message):
        load_module(directory, {"owner": "me"})


def test_a_directory_without_a_manifest_is_not_a_module(tmp_path):
    with pytest.raises(ModuleError, match="no module.yaml"):
        load_module(tmp_path, {})


PATHS = {"agents": {"type": "path"}, "cache": {"type": "path"}, "fixed": {"type": "path", "default": "/srv/fixed"}}


def test_a_path_setting_is_resolved_against_the_central_configuration_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    write_module(tmp_path / "mods", settings=PATHS)
    library = ModuleLibrary([tmp_path / "mods"], config_dir=tmp_path / "config")
    profile = {"agents": "{config_dir}/modules/sample/agents", "cache": "~/cache"}
    settings = library.instance("sample", "default", {"sample": {"default": profile}})
    assert settings == {
        "agents": str(tmp_path / "config" / "modules" / "sample" / "agents"),
        "cache": str(tmp_path / "home" / "cache"),
        "fixed": "/srv/fixed",
    }


@pytest.mark.parametrize("value, config_dir, message", [
    ("{project}/agents", "config", "setting 'agents' names a place Swarm does not know here; it may name {config_dir}"),
    ("{config_dir}/agents", None, "setting 'agents' names a place Swarm does not know here; no central configuration"),
])
def test_a_path_setting_naming_a_place_swarm_does_not_know_is_refused(tmp_path, value, config_dir, message):
    directory = write_module(tmp_path, settings=PATHS)
    with pytest.raises(ModuleError) as e:
        load_module(directory, {"agents": value}, config_dir=config_dir and tmp_path / config_dir)
    assert message in str(e.value)


def test_two_modules_with_one_name_in_different_places_each_run_their_own_code(tmp_path):
    first = write_module(tmp_path / "a", code="def create(settings):\n    return 'first'\n")
    second = write_module(tmp_path / "b", code="def create(settings):\n    return 'second'\n")
    assert load_module(first, {"owner": "me"}) == "first"
    assert load_module(second, {"owner": "me"}) == "second"


# Finding modules


def test_the_modules_found_are_those_in_the_sources_given_and_no_others(tmp_path):
    write_module(tmp_path / "a", "one")
    write_module(tmp_path / "b", "two")
    found = discover([tmp_path / "a", tmp_path / "b"])
    assert set(found) == {"one", "two"}
    assert found["one"].path == tmp_path / "a" / "one" and found["one"].manifest.provides == {"web_search": 1}


def test_a_source_may_be_one_module_directory(tmp_path):
    assert "one" in discover([write_module(tmp_path, "one")])


def test_two_modules_may_not_share_a_name(tmp_path):
    write_module(tmp_path / "a", "one")
    write_module(tmp_path / "b", "one")
    with pytest.raises(ModuleError, match="two modules are named 'one'"):
        discover([tmp_path / "a", tmp_path / "b"])


def test_a_source_that_is_not_a_directory_is_refused(tmp_path):
    with pytest.raises(ModuleError, match="is not a directory"):
        discover([tmp_path / "missing"])


# Choosing modules for a project


def test_the_library_names_what_is_available_when_asked_for_a_module_it_lacks(tmp_path):
    write_module(tmp_path)
    with pytest.raises(ModuleError, match="no module named 'simple'; available: .*sample"):
        ModuleLibrary([tmp_path]).dir("simple")


def test_a_profile_must_be_in_the_central_configuration_unless_it_is_the_default(tmp_path):
    write_module(tmp_path)
    library = ModuleLibrary([tmp_path])
    with pytest.raises(ModuleError, match="module 'sample' has no profile 'work'"):
        library.instance("sample", "work", {"sample": {"home": {"owner": "me"}}})
    assert library.instance("sample", "home", {"sample": {"home": {"owner": "me"}}})["owner"] == "me"


def test_a_module_may_only_be_chosen_for_a_module_type_it_provides(tmp_path):
    write_module(tmp_path)
    config = bench.config({"modules": {"harness": {"module": "sample"}}})
    with pytest.raises(ModuleError, match="module 'sample' is configured for harness but does not provide it"):
        ProjectModules(ModuleLibrary([DEFAULT_SET / "modules", tmp_path]), config)
