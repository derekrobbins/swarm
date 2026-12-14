"""`swarm init` copies the included configuration into the central configuration directory,
where it is the operator's to edit, and opens it."""

from __future__ import annotations

import io
import json
import shlex
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest
import yaml

from driver import DEFAULT_SET, INCLUDED, LEAF, Driver
from swarm.cli import main
from swarm.config import load_config
from swarm.errors import ConfigError
from swarm.init import Included, editor_command
from swarm.modules.contracts import HARNESS
from swarm.modules.loader import load_module
from swarm.skills import load_skills

HEADER = f"# Copied by swarm init from {INCLUDED.name} {INCLUDED.version}. This copy is your configuration: edit it here."


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("SWARM_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def editor(tmp_path, monkeypatch) -> Path:
    """An editor stand-in that records the arguments it was started with."""
    record = tmp_path / "editor.json"
    script = tmp_path / "editor.py"
    script.write_text(f"import json, sys; open({str(record)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    monkeypatch.setenv("VISUAL", shlex.join([sys.executable, str(script)]))
    return record


def opened(record: Path) -> list[list[str]]:
    return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []


def swarm(*args: str, included: Included | None = INCLUDED, expect: int = 0) -> str:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(args), included=included)
    assert code == expect, f"swarm {' '.join(args)} exited {code}: {err.getvalue()}{out.getvalue()}"
    return out.getvalue() + err.getvalue()


def included_files() -> list[Path]:
    return sorted(p.relative_to(INCLUDED.config) for p in INCLUDED.config.rglob("*") if p.is_file())


def test_init_copies_the_included_tree_and_opens_the_configuration(home, editor):
    out = swarm("init")
    config = home / "config"
    assert out.strip() == f"Copied the included configuration ({INCLUDED.name} {INCLUDED.version}) to {config}"
    for rel in included_files():
        assert (config / rel).is_file(), rel
        if rel != Path("config.yaml"):
            assert (config / rel).read_bytes() == (INCLUDED.config / rel).read_bytes()
    assert (config / "skills" / "classify.md").is_file()
    assert (config / "modules" / "pi" / "agents").is_dir()
    assert [argv[-1] for argv in opened(editor)] == [str(config / "config.yaml")]


def test_the_copy_records_where_it_came_from(home, editor):
    swarm("init")
    copied = (home / "config" / "config.yaml").read_text(encoding="utf-8").splitlines()
    assert copied[0] == HEADER
    assert copied[1:] == (INCLUDED.config / "config.yaml").read_text(encoding="utf-8").splitlines()


def test_init_leaves_an_existing_configuration_alone_and_opens_it(home, editor):
    central = home / "config" / "config.yaml"
    central.parent.mkdir(parents=True)
    central.write_text("projects_dir: ~/mine\n")
    out = swarm("init")
    assert out.strip() == (f"{central} already exists; opening it. "
                           "Use --force to replace it with the included configuration.")
    assert central.read_text() == "projects_dir: ~/mine\n"
    assert not (home / "config" / "skills").exists()
    assert [argv[-1] for argv in opened(editor)] == [str(central)]


def test_init_force_replaces_included_files_and_keeps_the_operators_own(home, editor):
    swarm("init")
    config = home / "config"
    (config / "config.yaml").write_text("projects_dir: ~/mine\n")
    (config / "skills" / "classify.md").write_text("my own classify\n")
    (config / "skills" / "triage.md").write_text("my extra skill\n")
    (config / "modules" / "pi" / "agents" / "poet.md").write_text("my extra agent\n")
    out = swarm("init", "--force")
    assert out.startswith("Copied the included configuration")
    assert (config / "config.yaml").read_text().splitlines()[0] == HEADER
    assert (config / "skills" / "classify.md").read_bytes() == (INCLUDED.config / "skills" / "classify.md").read_bytes()
    assert (config / "skills" / "triage.md").read_text() == "my extra skill\n"
    assert (config / "modules" / "pi" / "agents" / "poet.md").read_text() == "my extra agent\n"


def test_init_force_keeps_the_replaced_configuration_beside_the_copy(home, editor):
    config = home / "config"
    central, kept = config / "config.yaml", config / "config.yaml.bak"
    config.mkdir(parents=True)
    central.write_text("projects_dir: ~/mine\n")
    kept.write_text("an older backup\n")
    out = swarm("init", "--force")
    assert out.splitlines()[0] == f"Copied the included configuration ({INCLUDED.name} {INCLUDED.version}) to {config}"
    assert f"Kept {central} as {kept}" in out
    assert kept.read_text() == "projects_dir: ~/mine\n"
    assert central.read_text().splitlines()[0] == HEADER


def test_init_force_keeps_an_edited_state_machine_beside_the_copy(home, editor):
    swarm("init")
    config = home / "config"
    machine, kept = config / "machine.yaml", config / "machine.yaml.bak"
    machine.write_text("states: {mine: {}}\n")
    out = swarm("init", "--force")
    assert kept.read_text() == "states: {mine: {}}\n"
    assert machine.read_bytes() == (INCLUDED.config / "machine.yaml").read_bytes()
    assert f"Kept {machine} as {kept}" in out


def test_init_force_keeps_nothing_it_did_not_change(home, editor):
    swarm("init")
    out = swarm("init", "--force")
    assert "Kept" not in out
    assert list((home / "config").rglob("*.bak")) == []


def test_init_force_without_a_configuration_keeps_nothing(home, editor):
    out = swarm("init", "--force")
    assert "Kept" not in out
    assert not (home / "config" / "config.yaml.bak").exists()


@pytest.mark.parametrize("malformed", [
    {"skill_sources": 5},
    {"module_sources": 5},
    {"modules": 5},
    {"platforms": {sys.platform: 3}},
    {"platforms": {sys.platform: ["a"]}},
])
def test_init_repairs_a_malformed_configuration_that_every_other_command_refuses(home, editor, malformed):
    swarm("init")
    central = home / "config" / "config.yaml"
    central.write_text(yaml.safe_dump({**yaml.safe_load(central.read_text()), **malformed}))
    assert "already exists; opening it" in swarm("init")
    out = swarm("status", expect=1)
    assert out.startswith("swarm: ") and "Traceback" not in out
    with pytest.raises(ConfigError):
        load_config(central)


def test_init_runs_whatever_goes_wrong_loading_the_configuration(home, editor, monkeypatch):
    from swarm import cli

    def broken(_path):
        raise RuntimeError("a bug in loading")

    monkeypatch.setattr(cli, "load_config", broken)
    swarm("init")
    out = swarm("status", expect=1)
    assert out.startswith("swarm: ") and "a bug in loading" in out


def test_init_diff_shows_what_changed_upstream_without_changing_anything(home, editor, tmp_path):
    swarm("init")
    config = home / "config"
    (config / "skills" / "classify.md").write_text("my own classify\n")
    (config / "skills" / "triage.md").write_text("my extra skill\n")
    (config / "skills" / "review.md").unlink()
    before = {p: p.read_bytes() for p in config.rglob("*") if p.is_file()}
    newer = Included(config=INCLUDED.config, name=INCLUDED.name, version="9.9.9")

    out = swarm("init", "--diff", included=newer)

    assert out.splitlines()[0] == f"copied from {INCLUDED.name} {INCLUDED.version}; installed is {INCLUDED.name} 9.9.9"
    assert "-my own classify" in out
    shipped = (INCLUDED.config / "skills" / "classify.md").read_text().splitlines()[0]
    assert f"+{shipped}" in out
    assert "review.md" in out  # missing from the copy
    assert "triage.md" not in out  # the operator's own
    assert "config.yaml" not in out  # unchanged but for the header the copy records
    assert {p: p.read_bytes() for p in config.rglob("*") if p.is_file()} == before
    assert len(opened(editor)) == 1  # only the first init


def test_init_diff_compares_the_state_machine_the_configuration_names(home, editor):
    swarm("init")
    config = home / "config"
    (config / "flows").mkdir()
    moved = config / "flows" / "main.yaml"
    (config / "machine.yaml").rename(moved)
    central = config / "config.yaml"
    central.write_text(central.read_text().replace('state_machine: "{config_dir}/machine.yaml"',
                                                   'state_machine: "{config_dir}/flows/main.yaml"'))
    moved.write_text(moved.read_text() + "# mine\n")
    out = swarm("init", "--diff")
    assert f"--- {moved}" in out
    assert "-# mine" in out
    assert "/dev/null" not in out


def test_init_diff_of_an_unchanged_copy_says_so(home, editor):
    swarm("init")
    out = swarm("init", "--diff")
    assert out.splitlines() == [f"copied from {INCLUDED.name} {INCLUDED.version}; installed is {INCLUDED.name} {INCLUDED.version}",
                                "The copy matches the included configuration."]


def test_an_editor_with_arguments_is_split_like_a_shell_would(monkeypatch, tmp_path):
    path = tmp_path / "my config" / "config.yaml"
    monkeypatch.setenv("VISUAL", "code --wait")
    monkeypatch.setenv("EDITOR", "vi")
    assert editor_command(path) == ["code", "--wait", str(path)]
    monkeypatch.setenv("VISUAL", "'/Applications/My Editor/edit' -n")
    assert editor_command(path) == ["/Applications/My Editor/edit", "-n", str(path)]
    monkeypatch.delenv("VISUAL")
    assert editor_command(path) == ["vi", str(path)]


def test_without_an_editor_the_platform_opens_the_file(monkeypatch, tmp_path):
    path = tmp_path / "config.yaml"
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    for platform, command in (("darwin", ["open", "-t"]), ("linux", ["xdg-open"]), ("win32", ["cmd", "/c", "start", ""])):
        monkeypatch.setattr(sys, "platform", platform)
        assert editor_command(path) == [*command, str(path)]


def test_an_editor_given_with_arguments_is_started_with_them(home, tmp_path, monkeypatch):
    record = tmp_path / "editor.json"
    script = tmp_path / "an editor.py"
    script.write_text(f"import json, sys; open({str(record)!r}, 'w').write(json.dumps(sys.argv[1:]))\n")
    monkeypatch.setenv("VISUAL", f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} --wait")
    swarm("init")
    assert json.loads(record.read_text()) == ["--wait", str(home / "config" / "config.yaml")]


def test_an_editor_that_cannot_start_still_leaves_the_copy_and_exits_zero(home, tmp_path, monkeypatch):
    monkeypatch.setenv("VISUAL", str(tmp_path / "no-such-editor") + " --wait")
    central = home / "config" / "config.yaml"
    out = swarm("init")
    assert central.read_text().splitlines()[0] == HEADER
    assert str(central) in out.splitlines()[-1]
    assert str(central) in swarm("init").splitlines()[-1]


def test_init_without_an_included_set_says_to_write_the_file(home, editor):
    central = home / "config" / "config.yaml"
    out = swarm("init", included=None, expect=1)
    assert out.strip() == f"swarm: this swarm has no included configuration to copy; write {central} yourself"
    assert not central.exists()
    assert opened(editor) == []


def test_init_runs_without_a_configuration_and_every_other_command_still_refuses(home, editor):
    assert "run `swarm init`" in swarm("status", expect=1)
    swarm("init")
    swarm("status")


def test_the_copied_configuration_runs_an_item_end_to_end(tmp_path, monkeypatch):
    h = Driver(tmp_path, monkeypatch)
    central = h.home / "config"
    assert (central / "config.yaml").read_text().splitlines()[0] == HEADER
    assert (central / "skills" / "classify.md").read_bytes() == (INCLUDED.config / "skills" / "classify.md").read_bytes()
    h.new()
    h.script.write(LEAF)
    item = h.propose()
    h.run()
    assert h.path(item)[-1] == "merge"


def test_a_copy_that_fails_says_which_file_and_is_finished_by_the_next_init(home, editor):
    config = home / "config"
    (config / "skills" / "classify.md").mkdir(parents=True)  # in the way of a file
    out = swarm("init", expect=1)
    assert out.startswith("swarm: ") and str(config / "skills" / "classify.md") in out
    assert "Traceback" not in out
    assert not (config / "config.yaml").exists()  # written last: the copy is not complete
    assert opened(editor) == []
    (config / "skills" / "classify.md").rmdir()
    assert swarm("init").startswith("Copied the included configuration")
    for rel in included_files():
        assert (config / rel).is_file(), rel
    (config / "skills" / "review.md").unlink()
    (config / "skills" / "review.md").mkdir()
    out = swarm("init", "--force", expect=1)
    assert out.startswith("swarm: ") and str(config / "skills" / "review.md") in out


def test_a_windows_editor_path_keeps_its_backslashes(monkeypatch, tmp_path):
    path = tmp_path / "config.yaml"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("VISUAL", r"C:\Tools\vim.exe")
    assert editor_command(path) == [r"C:\Tools\vim.exe", str(path)]
    monkeypatch.setenv("VISUAL", r'"C:\Program Files\Vim\gvim.exe" -f')
    assert editor_command(path) == [r"C:\Program Files\Vim\gvim.exe", "-f", str(path)]


# The agents the included configuration ships, and the agent each worker runs as (ADR 0014).
AGENTS = {"coder", "reviewer", "researcher", "architect", "scout"}
AGENT_OF = {
    ("code", "code"): "coder",
    ("review", "review"): "reviewer",
    ("grill", "grill"): "reviewer",
    ("grill-arch", "grill-arch"): "architect",
    ("spec", "spec"): "architect",
    ("spec", "decompose"): "architect",
    ("research-code", "research-code"): "researcher",
    ("research-web", "research-web"): "researcher",
}


def test_every_agent_the_included_configuration_names_exists_and_passes_pis_check(home, editor):
    swarm("init")
    config_dir = home / "config"
    config = load_config(config_dir / "config.yaml")
    choice = config.module_choice(HARNESS)
    assert choice is not None and choice.module == "pi"
    # The real pi module, made from the copy's own profile, checks without starting Pi.
    pi = load_module(DEFAULT_SET / "modules" / "pi", config.profiles["pi"][choice.profile], config_dir=config_dir)
    named = {(state, step.skill): step.options.get("agent")
             for state, s in config.states.items() for step in s.work() if step.skill}
    assert {k: v for k, v in named.items() if v is not None} == AGENT_OF
    for (state, _), agent in AGENT_OF.items():
        assert pi.check_options({"agent": agent}) == [], state
    shipped = {p.stem for p in (config_dir / "modules" / "pi" / "agents").glob("*.md")}
    assert shipped == AGENTS
    assert not (config_dir / "modules" / "pi" / "agents" / ".gitkeep").exists()

    # A persona's tools only narrow its skills' tools: it names none they do not give.
    pi_code = sys.modules[type(pi).__module__]
    skills = load_skills([config_dir / "skills"])
    for (_, skill), name in AGENT_OF.items():
        agent = pi_code.read_agent(pi.agents_dir, name)
        given = {t for abstract in skills[skill].tools for t in pi_code.TOOL_MAP.get(abstract, [])}
        if "run_commands" in skills[skill].tools:
            given |= {"bash", "powershell"}  # one agent file serves every platform's shell
        assert agent.tools is None or set(agent.tools) <= given, (name, skill)
        assert agent.agents in ([], ["scout"]), name
    scout = pi_code.read_agent(pi.agents_dir, "scout")
    assert scout.agents == [] and set(scout.tools) == {"read", "grep", "find", "ls"}
    for name in ("reviewer", "architect"):
        assert set(pi_code.read_agent(pi.agents_dir, name).tools) == {"read", "grep", "find", "ls"}, name
