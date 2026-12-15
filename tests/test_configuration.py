"""Configuration, skills and modules: everything about the workflow is configurable and replaceable."""

from __future__ import annotations

import re
import sys
import textwrap
from pathlib import Path
from typing import get_args

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from driver import INCLUDED, LEAF, Driver, included_configuration, included_machine
from swarm.config import Limits, ModelServer

PASS = f'"{sys.executable}" -c "pass"'


@pytest.fixture
def h(tmp_path, monkeypatch) -> Driver:
    h = Driver(tmp_path, monkeypatch)
    h.new(verification=PASS)
    return h


def _calls(h: Driver, skill: str) -> list[dict]:
    return [c for c in h.script.calls() if c["context"]["skill"] == skill]


CUSTOM_TRIAGE = textwrap.dedent("""\
    ---
    working_copy: none
    time_limit: 120
    ---
    Triage the request and reply to it.
    """)


def test_a_completely_different_state_machine_runs_from_configuration_alone(h):
    defaults = included_machine()
    h.write_project_config({"verification": PASS})
    h.write_project_machine({
        "kinds": ["inquiry", "chore"],
        "facts": {**{f: None for f in defaults["facts"]}, "kind": {"type": "kind"}, "title": {"type": "title"},
                  "reply": {"type": "text", "description": "The reply."}, "dropped": {"type": "boolean"}},
        "commands": {**{c: None for c in defaults["commands"]},
                     "ask": {"help": "ask something", "create": {"state": "inbox"}},
                     "file": {"help": "file a chore", "create": {"state": "inbox", "kind": "chore"}},
                     "drop": {"move": {"state": "dropped", "facts": {"dropped": True}}}},
        "states": {
            **{s: None for s in defaults["states"]},
            "inbox": {"skill": "triage", "reads": ["request"], "writes": ["kind", "title", "reply"],
                      "next": ["answered", "parked"], "requires": ["no_kind"]},
            "answered": {"requires": [{"kind_is": "inquiry"}, {"has_fact": "reply"}]},
            "parked": {"requires": [{"kind_is": "chore"}]},
            "dropped": {"requires": [{"fact_true": "dropped"}]},
        },
    })
    h.write_skill(h.project_folder() / ".swarm" / "skills", "triage", CUSTOM_TRIAGE)
    h.script.write({"triage": [{"result": {"kind": "inquiry", "title": "Q", "reply": "42"}}]})
    q = int(h.cli("ask", "app", "what is six times seven?").split("#")[1])
    h.script.add(f"triage#{q + 1}", {"result": {"kind": "chore", "title": "C", "reply": "later"}})
    chore = int(h.cli("file", "app", "tidy up").split("#")[1])
    unwanted = int(h.cli("ask", "app", "never mind").split("#")[1])
    assert f"Moved app#{unwanted} to dropped." in h.cli("drop", h.ref(unwanted))
    h.run()
    assert h.path(q) == ["inbox", "answered"]
    assert h.path(chore) == ["inbox", "parked"]
    assert h.path(unwanted) == ["inbox", "dropped"]
    assert h.history(q)["facts"]["reply"] == "42"
    # A finished item is not moved.
    assert "Nothing to move." in h.cli("drop", h.ref(chore))
    # The default machine's commands are gone with it.
    assert "configures no 'propose' command" in h.cli("propose", "app", "x", expect=1)


def _one_skill_machine(h, skill_text: str, **extra) -> None:
    defaults = included_machine()
    h.write_project_config({"verification": PASS, **extra})
    h.write_project_machine({
        "facts": {**{f: None for f in defaults["facts"]}, "reply": {"type": "text", "description": "The reply."}},
        "commands": {**{c: None for c in defaults["commands"]}, "ask": {"help": "ask", "create": {"state": "inbox"}}},
        "states": {**{s: None for s in defaults["states"]},
                   "inbox": {"skill": "triage", "reads": ["request"], "writes": ["reply"], "next": ["done"],
                             "requires": [{"no_fact": "reply"}]},
                   "done": {"requires": [{"has_fact": "reply"}]}},
    })
    h.write_skill(h.project_folder() / ".swarm" / "skills", "triage", skill_text)


def test_a_machine_with_no_web_research_runs_without_web_search(h):
    _one_skill_machine(h, CUSTOM_TRIAGE, modules={"web_search": None})
    h.script.write({"triage": [{"result": {"reply": "T"}}]})
    q = int(h.cli("ask", "app", "hello").split("#")[1])
    h.run()
    assert h.path(q) == ["inbox", "done"]


def test_a_skill_with_search_web_requires_web_search(h):
    with_tool = CUSTOM_TRIAGE.replace("time_limit: 120", "time_limit: 120\ntools: [search_web]")
    _one_skill_machine(h, with_tool, modules={"web_search": None})
    out = h.cli("run", "--until-idle", expect=1)
    assert "module type web_search is required by skill" in out


def test_version_control_is_required_by_every_machine(h):
    _one_skill_machine(h, CUSTOM_TRIAGE, modules={"version_control": None})
    out = h.cli("run", "--until-idle", expect=1)
    assert "module type version_control is required" in out


def test_without_a_default_model_a_skill_runs_on_a_declared_model(h):
    # Servers and models declared, but default_model left as swarm init copied it.
    h.write_central(default_model=None)
    h.script.write(LEAF)
    item = h.propose("say hello")
    h.run()
    assert h.item(item)["state"] == "merge"
    assert [r["model"] for r in h.runs(item, "classify")] == ["m"]


def test_swarm_refuses_to_start_when_no_model_is_declared(h):
    h.central["models"], h.central["default_model"] = {}, None
    h.write_central()
    item = h.propose("say hello")
    out = h.cli("run", "--until-idle", expect=1)
    assert "project 'app': state 'classify' runs skill 'classify', but no model is declared: add one under models:" in out
    assert h.item(item)["stalled"] is False


def test_a_skill_setting_alone_gives_its_step_a_model(h):
    _one_skill_machine(h, CUSTOM_TRIAGE)
    h.write_central(default_model=None, skills={"triage": {"model": "m"}})
    h.script.write({"triage": [{"result": {"reply": "T"}}]})
    q = int(h.cli("ask", "app", "hello").split("#")[1])
    h.run()
    assert h.path(q) == ["inbox", "done"]


def test_a_project_overrides_one_state_and_keeps_the_rest_of_the_central_machine(h):
    strict = (INCLUDED.config / "skills" / "review.md").read_text()
    h.write_skill(h.project_folder() / ".swarm" / "skills", "strict-review", strict.replace("You review", "You strictly review"))
    h.write_project_machine({"states": {"review": {"skill": "strict-review"}}})
    h.script.write({**LEAF, "strict-review": [{"result": {"review_passed": True, "review_notes": "strictly fine"}}]})
    item = h.propose()
    h.run()
    assert h.path(item)[-3:] == ["code", "review", "merge"]
    assert [r["skill"] for r in h.runs(item)][-1] == "strict-review"
    assert "You strictly review" in _calls(h, "strict-review")[0]["instructions"]


def test_a_projects_configuration_may_not_hold_the_state_machine(h):
    project = h.project_folder() / ".swarm"
    said = f"{project / 'config.yaml'}: states belongs in the project's state machine, {project / 'machine.yaml'}"
    h.write_project_config({"verification": PASS, "states": {"expand": {"next": ["grill"]}}})
    assert said in h.cli("run", "--until-idle", expect=1)
    h.write_project_config({"verification": PASS, "platforms": {sys.platform: {"states": {"expand": {"next": ["grill"]}}}}})
    assert said in h.cli("run", "--until-idle", expect=1)


def test_a_project_may_not_choose_its_own_state_machine(h):
    h.write_project_config({"verification": PASS, "state_machine": "{project}/m.yaml"})
    assert "state_machine may only be set in the central configuration" in h.cli("run", "--until-idle", expect=1)


def test_a_projects_machine_file_holds_only_the_machine(h):
    machine = h.project_folder() / ".swarm" / "machine.yaml"
    h.write_project_machine({"verification": PASS})
    assert (f"{machine}: verification belongs in the configuration, not the state machine, which holds only "
            "kinds, facts, commands, states and platforms") in h.cli("run", "--until-idle", expect=1)
    h.write_project_machine({"state_machine": "{project}/m.yaml"})
    assert (f"{machine}: state_machine may only be set in the central configuration"
            in h.cli("run", "--until-idle", expect=1))


def test_a_configuration_change_takes_effect_when_saved_without_merging_anything(h):
    h.script.write(LEAF)
    first = h.propose("first")
    h.run()
    assert h.path(first)[-1] == "merge"
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"expand": {"next": ["grill"]}, "grill": {"requires": [{"has_fact": "description"}]}}})
    second = h.propose("second")
    h.run()
    assert "grill-arch" not in h.path(second)


def test_skills_are_overridden_centrally_and_then_per_project(h):
    shipped = (INCLUDED.config / "skills" / "classify.md").read_text()
    h.write_skill(h.home / "config" / "skills", "classify", shipped.replace("You classify", "CENTRAL classify"))
    h.script.write(LEAF)
    h.propose("a")
    h.run()
    assert _calls(h, "classify")[0]["instructions"].startswith("CENTRAL")
    h.write_skill(h.project_folder() / ".swarm" / "skills", "classify", shipped.replace("You classify", "PROJECT classify"))
    h.propose("b")
    h.run()
    assert _calls(h, "classify")[1]["instructions"].startswith("PROJECT")


def test_each_skill_can_use_its_own_model_with_its_declared_context_window(h):
    h.write_central(
        models={"big": {"id": "big-model", "servers": ["gpu"], "context_window": 65536, "thinking": "high"},
                "small": {"id": "small-model", "servers": ["gpu"], "context_window": 4096}},
        default_model="big",
        skills={"classify": {"model": "small", "thinking": "off"}},
    )
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert _calls(h, "classify")[0]["model"] == {"id": "small-model", "context_window": 4096, "thinking": "off"}
    assert _calls(h, "expand")[0]["model"] == {"id": "big-model", "context_window": 65536, "thinking": "high"}
    assert h.runs(item, "classify")[0]["model"] == "small"


def test_a_steps_models_outrank_the_skills_setting_which_outranks_the_default_model(h):
    h.write_central(
        models={"big": {"id": "big-model", "servers": ["gpu"], "context_window": 65536, "thinking": "high"},
                "small": {"id": "small-model", "servers": ["gpu"], "context_window": 8192},
                "tiny": {"id": "tiny-model", "servers": ["gpu"], "context_window": 4096}},
        default_model="big",
        skills={"classify": {"model": "small", "thinking": "medium"}, "expand": {"model": "small", "thinking": "off"}},
    )
    # The one-step shorthand carries a state's models (one name is a list of one) and thinking.
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"models": "tiny", "thinking": "low"}}})
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert _calls(h, "classify")[0]["model"] == {"id": "tiny-model", "context_window": 4096, "thinking": "low"}
    assert _calls(h, "expand")[0]["model"] == {"id": "small-model", "context_window": 8192, "thinking": "off"}
    assert _calls(h, "spec")[0]["model"] == {"id": "big-model", "context_window": 65536, "thinking": "high"}
    assert [h.runs(item, s)[0]["model"] for s in ("classify", "expand", "spec")] == ["tiny", "small", "big"]


def test_a_step_naming_an_undeclared_model_is_refused(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"expand": {"steps": [
        {"skill": "expand", "reads": ["request"], "writes": ["description", "research_requests"], "models": ["m", "huge"]},
    ]}}})
    out = h.cli("propose", "app", "x", expect=1)
    assert "'huge'" in out and "not a declared model" in out


@pytest.mark.parametrize("key", ["model: m", "thinking: high"])
def test_a_skill_naming_its_model_is_refused(h, key):
    skill = f"---\n{key}\nworking_copy: none\ntime_limit: 60\n---\nGo.\n"
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", skill)
    out = h.cli("run", "--until-idle", expect=1)
    assert "a skill does not choose its model; set models/thinking on the step or under skills: in the configuration" in out


def test_a_skill_must_give_its_time_limit(h):
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", "---\nworking_copy: none\n---\nGo.\n")
    assert "time_limit" in h.cli("run", "--until-idle", expect=1)


def test_a_limit_left_out_of_the_configuration_is_refused():
    limits = dict(included_configuration()["limits"])
    del limits["visit_limit"]
    with pytest.raises(ValidationError, match="visit_limit"):
        Limits.model_validate(limits)


UPGRADE_ROUTE = ("the central configuration is now the whole configuration. Move this file aside, run `swarm init` "
                 "to copy the included configuration, then re-apply your own settings (such as model_servers, models, "
                 "default_model, modules and profiles) to the new copy")


def test_nothing_lies_under_the_central_configuration(h):
    machine = h.home / "config" / "machine.yaml"
    del h.machine["states"]
    del h.machine["facts"]
    h.write_machine()
    out = h.cli("status", expect=1)
    assert out.strip() == f"swarm: {machine} lacks facts, states: a state machine gives its kinds, facts, commands and states"
    h.write_machine(states=included_machine()["states"], facts=included_machine()["facts"])
    del h.central["limits"]["visit_limit"]
    h.write_central()
    out = h.cli("status", expect=1)
    assert "is invalid" in out and "visit_limit" in out


def test_a_central_file_from_an_earlier_swarm_says_how_to_upgrade_in_one_message(h):
    central = h.home / "config" / "config.yaml"
    central.write_text(textwrap.dedent("""\
        projects_dir: ~/projects
        model_servers:
          desk: {url: http://desk.local:8080/v1}
        models:
          qwen: {id: qwen4-35b-a3b, servers: [desk], context_window: 32768}
        default_model: qwen
        modules:
          agent: {module: pi}
          model: {module: openai}
        profiles: {}
        """), encoding="utf-8")
    out = h.cli("status", expect=1)
    missing = "limits, module_sources, skill_sources, skills, state_machine, verification, web, worker_environment"
    assert out.strip() == f"swarm: {central} lacks {missing}: {UPGRADE_ROUTE}"


# The state machine's own file


def test_the_state_machine_is_read_from_the_file_the_configuration_names(h):
    config = h.home / "config"
    (config / "flows").mkdir()
    (config / "machine.yaml").rename(config / "flows" / "main.yaml")
    h.write_central(state_machine="flows/main.yaml")  # relative to the configuration's directory
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.path(item)[-1] == "merge"
    h.write_central(state_machine="{config_dir}/flows/main.yaml")
    h.cli("status")


def test_a_central_configuration_holding_the_state_machine_says_how_to_move_it(h):
    central = h.home / "config" / "config.yaml"
    single = {k: v for k, v in h.central.items() if k != "state_machine"}
    single.update(included_machine())
    central.write_text(yaml.safe_dump(single, sort_keys=False), encoding="utf-8")
    said = (
        f"swarm: {central} holds kinds, facts, commands, states, which now belong to the state machine in a file of "
        f"its own (ADR 0015). Move them, with any under platforms:, to {central.parent / 'machine.yaml'} and add "
        f'state_machine: "{{config_dir}}/machine.yaml" to {central}, or run `swarm init --force` to copy the '
        "included configuration and state machine, keeping your files as .bak")
    for command in (["status"], ["new", "other"], ["propose", "app", "x"], ["run", "--until-idle"]):
        assert h.cli(*command, expect=1).strip() == said, command
    single = {k: v for k, v in h.central.items() if k != "state_machine"}
    single["states"] = included_machine()["states"]
    central.write_text(yaml.safe_dump(single, sort_keys=False), encoding="utf-8")
    assert "holds states, which now belongs to the state machine" in h.cli("status", expect=1)


def test_a_central_configuration_lacking_only_state_machine_says_to_name_it(h):
    central = h.home / "config" / "config.yaml"
    del h.central["state_machine"]
    h.write_central()
    assert h.cli("status", expect=1).strip() == (
        f"swarm: {central} lacks state_machine: name the file holding the state machine, such as "
        'state_machine: "{config_dir}/machine.yaml"')


def test_the_included_configuration_leaves_the_web_ui_off():
    assert included_configuration()["web"] is None


def test_a_central_configuration_lacking_only_web_says_what_to_add(h):
    central = h.home / "config" / "config.yaml"
    del h.central["web"]
    h.write_central()
    assert h.cli("status", expect=1).strip() == (
        f'swarm: {central} lacks web: add "web: null" to leave the web UI off, or '
        '"web: {host: 127.0.0.1, port: 8377}" to have swarm run serve it (ADR 0016)')


def test_a_project_may_not_switch_the_web_ui_on(h):
    h.write_project_config({"web": {"host": "127.0.0.1", "port": 8377}})
    assert "web may only be set in the central configuration" in h.cli("propose", "app", "x", expect=1)


@pytest.mark.parametrize("web", [
    {"host": "127.0.0.1", "port": 8377}, {"host": "localhost", "port": 8377}, {"host": "::1", "port": 8377},
    {"host": "0.0.0.0", "port": 8377, "token": {"env": "SWARM_WEB_TOKEN"}},
])
def test_a_web_ui_on_loopback_or_with_a_token_is_accepted(h, web):
    h.write_central(web=web)
    h.cli("status")


@pytest.mark.parametrize("web, message", [
    ({"host": "0.0.0.0", "port": 8377}, "web: host '0.0.0.0' is not the loopback address, so anyone who can reach it acts as the operator"),
    ({"host": "192.168.1.5", "port": 8377}, "name a token, such as token: {env: SWARM_WEB_TOKEN}"),
    ({"host": "0.0.0.0", "port": 8377, "token": "sekrit"}, "{env: NAME}; never the token itself"),
    ({"host": "127.0.0.1", "port": 0}, "is invalid"),
    ({"host": "127.0.0.1", "port": 70000}, "is invalid"),
    ({"host": "127.0.0.1"}, "is invalid"),
    ({"host": "", "port": 8377, "token": {"env": "SWARM_WEB_TOKEN"}}, "is invalid"),
])
def test_a_web_ui_that_would_be_open_or_malformed_is_refused(h, web, message):
    h.write_central(web=web)
    assert message in h.cli("status", expect=1)


def test_the_state_machine_must_name_a_file_not_a_package(h):
    h.write_central(state_machine="package:swarm_defaults/config/machine.yaml")
    assert h.cli("status", expect=1).strip() == (
        "swarm: state_machine names a file, not an installed package's: copy the state machine into your "
        "configuration directory and name it there (ADR 0015)")
    h.write_central(state_machine="{project}/m.yaml")
    assert h.cli("status", expect=1).strip() == (
        "swarm: state_machine '{project}/m.yaml' names a place Swarm does not know here; it may start from {config_dir}")


def test_a_missing_state_machine_file_is_refused_with_its_path(h):
    machine = h.home / "config" / "machine.yaml"
    machine.unlink()
    assert h.cli("status", expect=1).strip() == f"swarm: state_machine names {machine}, which does not exist"
    h.write_central(state_machine="{config_dir}")
    assert h.cli("status", expect=1).strip() == f"swarm: state_machine names {machine.parent}, which is not a file"


def test_the_state_machine_may_be_named_from_the_home_directory(h, monkeypatch):
    home = h.tmp / "operator"
    (home / "flows").mkdir(parents=True)
    (h.home / "config" / "machine.yaml").rename(home / "flows" / "main.yaml")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    h.write_central(state_machine="~/flows/main.yaml")
    h.cli("status")


def test_a_state_machine_file_holds_only_the_machine(h):
    machine = h.home / "config" / "machine.yaml"
    said = (f"swarm: {machine}: verification belongs in the configuration, not the state machine, which holds only "
            "kinds, facts, commands, states and platforms")
    h.write_machine(verification="x")
    assert h.cli("status", expect=1).strip() == said
    del h.machine["verification"]
    h.write_machine(platforms={sys.platform: {"verification": "x"}})
    assert h.cli("status", expect=1).strip() == said


def test_without_a_configuration_every_command_but_init_says_to_run_init(h):
    central = h.home / "config" / "config.yaml"
    central.unlink()
    said = f"swarm: no configuration at {central}; run `swarm init` to start from the included one"
    for command in (["status"], ["new", "other"], ["propose", "app", "say hello"]):
        assert said in h.cli(*command, expect=1)
    assert not h.project_folder("other").exists()


def test_a_model_server_must_say_how_many_slots_it_has():
    with pytest.raises(ValidationError, match="slots"):
        ModelServer.model_validate({"url": "http://a.invalid"})


def test_a_model_servers_key_comes_from_where_the_configuration_names_and_never_from_the_file(h, monkeypatch):
    monkeypatch.setenv("GPU_KEY", "sekrit")
    h.write_central(model_servers={"gpu": {"url": "http://a.invalid", "slots": 1, "api_key": {"env": "GPU_KEY"}}})
    h.script.write(LEAF)
    h.propose()
    h.run()
    assert _calls(h, "classify")[0]["server"] == {"url": "http://a.invalid", "api_key": "sekrit"}
    assert "sekrit" not in (h.home / "config" / "config.yaml").read_text()

    h.write_central(model_servers={"gpu": {"url": "http://a.invalid", "slots": 1, "api_key": "sekrit"}})
    assert "never the key itself" in h.cli("run", "--until-idle", expect=1)


def test_a_module_secret_must_name_its_source(h, tmp_path):
    mod = _module(tmp_path, "keyed-search", provides="web_search", settings={"token": {"type": "secret"}})
    h.write_central(module_sources=[*h.central["module_sources"], str(mod)],
                    modules={"web_search": {"module": "keyed-search"}},
                    profiles={"keyed-search": {"default": {"token": "plain-text"}}})
    assert "never the value itself" in h.cli("run", "--until-idle", expect=1)


def test_a_key_written_twice_in_a_configuration_file_is_refused(h):
    # As when the commented example is uncommented above the lines swarm init copied.
    path = h.home / "config" / "config.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "\nmodels: {}\ndefault_model: null\n", encoding="utf-8")
    out = h.cli("status", expect=1)
    assert f"{path}: models is written twice (lines " in out


def test_a_key_written_twice_in_a_nested_mapping_is_refused(h):
    path = h.project_folder() / ".swarm" / "machine.yaml"
    path.write_text("states:\n  expand:\n    requires: [no_kind]\n  expand:\n    requires: [has_kind]\n", encoding="utf-8")
    out = h.cli("run", "--until-idle", expect=1)
    assert f"{path}: expand is written twice (lines 2 and 4)" in out


def test_a_merge_key_may_be_overridden_in_a_configuration_file(h):
    path = h.project_folder() / ".swarm" / "config.yaml"
    path.write_text("x-limits: &base {poll_interval: 0, depth_limit: 3}\n"
                    "limits:\n  <<: *base\n  depth_limit: 4\n", encoding="utf-8")
    h.cli("status")


def test_an_invalid_requirement_is_refused_before_anything_runs(h):
    h.propose()
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"expand": {"requires": ["is_shiny"]}}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "unknown check 'is_shiny'" in out
    assert h.items()[0]["state"] == "classify"  # status still works; nothing ran


def test_a_state_naming_a_missing_skill_is_refused(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"grill": {"skill": "nonexistent"}}})
    assert "uses skill 'nonexistent', which does not exist" in h.cli("run", "--until-idle", expect=1)


def test_a_project_cannot_add_module_sources_or_profiles(h):
    h.write_project_config({"module_sources": ["/tmp/evil"]})
    assert "may only be set in the central configuration" in h.cli("propose", "app", "x", expect=1)


def test_a_module_with_a_mismatched_contract_is_refused_at_startup(h, tmp_path):
    mod = _module(tmp_path, "old-search", provides="web_search", contract=7)
    h.write_central(module_sources=[*h.central["module_sources"], str(mod)],
                    modules={"web_search": {"module": "old-search"}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "implements web_search contract 7, but this Swarm speaks contract 1" in out


def test_missing_packages_are_reported_not_installed(h, tmp_path):
    mod = _module(tmp_path, "needy-search", provides="web_search", requires=["surely_not_installed_pkg"])
    h.write_central(module_sources=[*h.central["module_sources"], str(mod)],
                    modules={"web_search": {"module": "needy-search"}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "needs packages that are not installed: surely_not_installed_pkg" in out


def test_modules_can_supply_checks_for_requirements_and_tools_for_workers(h, tmp_path):
    mod = _module(
        tmp_path, "tickets", provides="web_search",
        checks=[{"name": "has_label", "args": ["label"]}],
        tools=[{"name": "lookup_ticket", "description": "Look up a ticket.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}}}],
        code=textwrap.dedent("""\
            class Tickets:
                def __init__(self, settings): pass
                def search(self, query, limit): return []
                def fetch(self, url): return {"url": url, "content": ""}
                def check(self, name, item, arg): return arg in (item["facts"].get("labels") or [])
                def call_tool(self, name, args): return {"ticket": args["id"], "status": "open"}
            def create(settings): return Tickets(settings)
            """),
    )
    h.write_central(module_sources=[*h.central["module_sources"], str(mod)], modules={"web_search": {"module": "tickets"}})
    skill = textwrap.dedent("""\
        ---
        working_copy: base
        time_limit: 600
        tools: [read_files, lookup_ticket]
        ---
        Label the item.
        """)
    h.write_skill(h.project_folder() / ".swarm" / "skills", "label", skill)
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"facts": {"labels": {"type": "text_list"}}, "states": {
        "classify": {"skill": "label", "reads": ["request"], "writes": ["labels"], "next": ["urgent", "rejected"]},
        "urgent": {"requires": [{"tickets.has_label": "urgent"}]},
    }})
    h.script.write({"label": [{"tool_calls": [{"name": "lookup_ticket", "args": {"id": "T-1"}}], "result": {"labels": ["urgent"]}}]})
    item = h.propose("fix the outage")
    h.run()
    assert h.path(item) == ["classify", "urgent"]
    (run,) = h.runs(item, "label")
    assert 'lookup_ticket -> {"result": {"ticket": "T-1", "status": "open"}}' in run["log"]


def test_a_skill_naming_a_tool_no_module_supplies_is_refused(h):
    skill = "---\nworking_copy: base\ntime_limit: 60\ntools: [teleport]\n---\nGo.\n"
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", skill)
    assert "names tool 'teleport'" in h.cli("run", "--until-idle", expect=1)


def _module(tmp_path: Path, name: str, provides: str, contract: int = 1, settings: dict | None = None,
            requires: list[str] | None = None, checks: list | None = None, tools: list | None = None,
            code: str | None = None, options: dict | None = None) -> Path:
    import yaml

    d = tmp_path / "mods" / name
    d.mkdir(parents=True)
    manifest = {"name": name, "version": "0.1.0", "provides": {provides: contract}, "entry": "mod.py:create",
                "settings": settings or {}, "options": options or {}, "requires": requires or [], "checks": checks or [],
                "tools": tools or []}
    (d / "module.yaml").write_text(yaml.safe_dump(manifest))
    (d / "mod.py").write_text(code or textwrap.dedent("""\
        class M:
            def __init__(self, settings): pass
            def search(self, query, limit): return []
            def fetch(self, url): return {"url": url, "content": ""}
        def create(settings): return M(settings)
        """))
    return d


def test_a_model_servers_key_can_come_only_from_an_environment_variable(h):
    h.write_central(model_servers={"gpu": {"url": "http://a.invalid", "slots": 1, "api_key": {"login": "gh"}}})
    assert "{env: NAME}" in h.cli("run", "--until-idle", expect=1)


def test_a_skill_may_not_declare_what_it_reads_or_writes(h):
    skill = "---\nworking_copy: none\ntime_limit: 60\nresult:\n  x: text\n---\nGo.\n"
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", skill)
    assert "belongs to the step that runs the skill" in h.cli("run", "--until-idle", expect=1)


def test_every_fact_a_step_writes_or_reads_is_defined_once_in_the_facts_table(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"grill": {"writes": ["questions", "sketch"]}}})
    assert "names fact 'sketch', which is not in the facts table" in h.cli("propose", "app", "x", expect=1)
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"grill": {"reads": ["request", "mood"]}}})
    assert "reads 'mood', which is neither an item property nor in the facts table" in h.cli("propose", "app", "x", expect=1)


def test_a_fact_definition_changes_what_every_worker_writing_it_is_asked_for(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"facts": {"title": {"type": "title", "description": "Under 30 characters."}}})
    h.script.write(LEAF)
    h.propose()
    h.run()
    schema = _calls(h, "classify")[0]["schema"]
    assert schema["properties"]["title"]["description"] == "Under 30 characters."


def test_the_old_agent_module_type_is_refused_with_its_new_name(h):
    h.write_central(modules={"agent": {"module": "fake-harness"}})
    assert "the agent module type is now harness" in h.cli("propose", "app", "x", expect=1)


def test_the_old_model_module_type_is_refused(h):
    h.write_central(modules={"model": {"module": "fake-harness"}})
    assert "the model module type is gone; every worker runs through the harness" in h.cli("propose", "app", "x", expect=1)


def test_a_skill_naming_runs_on_is_refused(h):
    skill = "---\nruns_on: model\nworking_copy: none\ntime_limit: 60\n---\nGo.\n"
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", skill)
    assert "every worker runs through the harness; remove runs_on" in h.cli("run", "--until-idle", expect=1)


def test_a_skill_with_no_working_copy_may_not_read_or_edit_files(h):
    skill = "---\nworking_copy: none\ntime_limit: 60\ntools: [read_files]\n---\nGo.\n"
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", skill)
    assert "no working copy cannot use read_files" in h.cli("run", "--until-idle", expect=1)


def test_a_skill_must_say_whether_it_has_a_working_copy(h):
    h.write_skill(h.project_folder() / ".swarm" / "skills", "expand", "---\ntime_limit: 60\ntools: []\n---\nGo.\n")
    assert "working_copy" in h.cli("run", "--until-idle", expect=1)


def test_history_names_the_harness_that_ran_each_worker(h):
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    runs = h.runs(item)
    assert runs and {r["runs_on"] for r in runs} == {"fake-harness"}


# Per-run options a harness declares and a step gives (ADR 0014)


def test_a_steps_options_reach_the_harness(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"agent": "scout"}}}})
    h.script.write(LEAF)
    h.propose()
    h.run()
    assert _calls(h, "classify")[0]["options"] == {"agent": "scout"}
    assert _calls(h, "expand")[0]["options"] == {}


def test_a_project_unsets_an_option_the_central_state_sets_with_null(h):
    h.write_machine(states={"classify": {"options": {"agent": "scout"}}})
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"agent": None}}}})
    h.script.write(LEAF)
    h.propose()
    h.run()
    assert _calls(h, "classify")[0]["options"] == {}


def test_a_project_drops_every_option_of_a_state_with_null(h):
    h.write_machine(states={"classify": {"options": {"agent": "scout"}}})
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": None}}})
    h.script.write(LEAF)
    h.propose()
    h.run()
    assert _calls(h, "classify")[0]["options"] == {}


def test_an_option_the_harness_does_not_declare_is_refused(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"colour": "red"}}}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "state 'classify'" in out and "colour" in out


def test_an_option_of_the_wrong_type_is_refused(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"agent": 3}}}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "state 'classify'" in out and "'agent' must be string" in out


def test_the_harness_refuses_options_it_cannot_honour_before_anything_runs(h):
    h.write_central(profiles={"fake-harness": {"default": {"agents": ["scout"]}}})
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"agent": "ghost"}}}})
    h.script.write(LEAF)
    h.propose()
    out = h.cli("run", "--until-idle", expect=1)
    assert "state 'classify'" in out and "no agent named 'ghost'" in out
    assert h.script.calls() == []


def test_a_harness_whose_check_of_the_options_fails_is_refused_by_name(h, tmp_path):
    mod = _module(tmp_path, "brittle-harness", provides="harness", options={"agent": {"type": "string"}},
                  code=textwrap.dedent("""\
                      class M:
                          def __init__(self, settings): pass
                          def run(self, request): return {"ok": False, "error": "never", "log": ""}
                          def cancel(self, run_id): pass
                          def check_options(self, options): raise OSError("the agents directory is unreadable")
                      def create(settings): return M(settings)
                      """))
    h.write_central(module_sources=[*h.central["module_sources"], str(mod)], modules={"harness": {"module": "brittle-harness"}})
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {"options": {"agent": "scout"}}}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "state 'classify': module 'brittle-harness' failed checking options: the agents directory is unreadable" in out
    assert "Traceback" not in out


def test_an_action_step_with_options_is_refused(h):
    h.write_project_config({"verification": PASS})
    h.write_project_machine({"states": {"classify": {
        "skill": None, "reads": [], "writes": [], "action": "note", "with": {"text": "x"}, "options": {"agent": "scout"},
    }}})
    out = h.cli("run", "--until-idle", expect=1)
    assert "runs no worker" in out and "options" in out


# The README's configuration reference lists what core accepts, so it cannot drift from it.

README = Path(__file__).resolve().parents[1] / "README.md"


def _reference() -> dict[str, list[list[str]]]:
    """Each table of the README's configuration reference, by its heading: the rows' cells."""
    text = README.read_text(encoding="utf-8").split("\n## Configuration reference\n", 1)[1].split("\n## ", 1)[0]
    tables: dict[str, list[list[str]]] = {}
    heading = ""
    for line in text.splitlines():
        if line.startswith("### "):
            heading = line[4:].strip()
        elif line.startswith("| `"):
            tables.setdefault(heading, []).append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return tables


def _names(cell: str) -> set[str]:
    return set(re.findall(r"`([^`]+)`", cell))


def _keys(model: type[BaseModel]) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


def test_every_construct_the_reference_lists_is_one_core_accepts():
    from swarm.actions import REGISTRY
    from swarm.config import MACHINE_KEYS, CommandDef, Config, StateDef, Step
    from swarm.facts import TYPES, Creates, FactDef
    from swarm.machine import CHECK_NAMES
    from swarm.modules.contracts import ALL_TYPES
    from swarm.modules.manifest import Manifest, SettingSpec, SettingType
    from swarm.skills import _Front

    tables = _reference()
    listed = {heading: [row[0].strip("`") for row in rows] for heading, rows in tables.items()}
    expected = {
        "Top-level keys": _keys(Config) - set(MACHINE_KEYS) | {"platforms"},
        "State machine keys": set(MACHINE_KEYS) | {"platforms"},
        "State keys": _keys(StateDef),
        "Step keys": _keys(Step),
        "Requirements": set(CHECK_NAMES) | {"not", "any"},
        "Actions": set(REGISTRY),
        "Fact types": set(TYPES),
        "Fact keys": _keys(FactDef),
        "`creates` keys": _keys(Creates),
        "Command keys": _keys(CommandDef),
        "Skill front matter": _keys(_Front),
        "Module types": set(ALL_TYPES),
        "Module manifest keys": _keys(Manifest),
        "Setting and option keys": _keys(SettingSpec),
        "Setting and option types": set(get_args(SettingType)),
    }
    assert set(listed) == set(expected)
    for heading, names in expected.items():
        assert sorted(listed[heading]) == sorted(names), heading
    # Each action's row names the module types it needs.
    for name, _with, needs, *_ in tables["Actions"]:
        assert _names(needs) == set(REGISTRY[name.strip("`")].needs), name
