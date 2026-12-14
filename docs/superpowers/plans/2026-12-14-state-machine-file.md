# State Machine File Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The state machine (`kinds`, `facts`, `commands`, `states`) moves out of `config.yaml` into its own file. The central `config.yaml` names that file with `state_machine:`, and a project changes the machine in its own `.swarm/machine.yaml`.

**Architecture:** `load_config` reads the central `config.yaml`, then the file its `state_machine` key names, and merges the two into the same `Config` as today. For a project it then merges `.swarm/config.yaml` and `.swarm/machine.yaml` over the result. Every file holds only its own keys. The included configuration ships as the pair `config.yaml` + `machine.yaml`, so `swarm init` copies both without changes to its copying code. `swarm init --force` now keeps every file it replaces with different content, so an edited `machine.yaml` is not lost.

**Tech Stack:** Python 3.13, pydantic 2, PyYAML, pytest, pyright, uv workspace.

**Spec:** `docs/adr/0015-the-state-machine-is-its-own-file.md`, `GLOSSARY.md` (State machine, Central configuration), and ADR 0012 (the copy, the worked example). Grilling decisions not written in the ADR: the machine file holds exactly `kinds`, `facts`, `commands`, `states` (plus `platforms`); `skills`, all of `limits`, `skill_sources` and `verification` stay in `config.yaml`; the version header stays on `config.yaml` only; migration is the error message alone.

## Global Constraints

- Machine keys: `MACHINE_KEYS = ("kinds", "facts", "commands", "states")` in `src/swarm/config.py`. A machine file may also hold `platforms`.
- Central key: `state_machine`. It is required, central only (added to `CENTRAL_ONLY_KEYS`), and is a field `state_machine: str` on `Config`.
- Included file: `defaults/src/swarm_defaults/config/machine.yaml`. The included `config.yaml` says `state_machine: "{config_dir}/machine.yaml"`.
- Project file: `.swarm/machine.yaml` (`PROJECT_MACHINE_NAME = "machine.yaml"`). It is optional; `swarm new` does not create it.
- `state_machine` resolves like a source path: `{config_dir}` is the only place it may name. `~` expands. A relative path is taken from the central configuration's directory. `package:` is refused.
- No file under `src/swarm/` names `machine.yaml` except as `PROJECT_MACHINE_NAME`. Check: `grep -rn "machine.yaml" src/swarm` prints only that constant's line and docstrings.
- Fixed copy (`{central}` is the central file's path, `{dir}` its directory, `{machine}` a machine file's path, `{keys}` the offending keys joined by `, `: machine keys in `MACHINE_KEYS` order, any other keys sorted):
  - M1, a central `config.yaml` that holds machine keys: `` {central} holds {keys}, which now belong to the state machine in a file of its own (ADR 0015). Move them to {dir}/machine.yaml and add state_machine: "{config_dir}/machine.yaml" to {central}, or run `swarm init --force` to copy the included configuration and state machine, keeping your files as .bak `` (`{config_dir}` is written literally).
  - M2, a machine file that lacks a machine key: `{machine} lacks {keys}: a state machine gives its kinds, facts, commands and states`
  - M3, a machine file that holds other keys: `{machine}: {keys} belong in the configuration, not the state machine, which holds only kinds, facts, commands, states and platforms`
  - M4, a `package:` value: `state_machine names a file, not an installed package's: copy the state machine into your configuration directory and name it there (ADR 0015)`
  - M5, an unknown place: `` state_machine {value!r} names a place Swarm does not know here; it may start from {config_dir} `` (literal `{config_dir}`)
  - M6, a missing file: `state_machine names {path}, which does not exist`
  - M7, a project `config.yaml` that holds machine keys: `{project_file}: {keys} belong in the project's state machine, {project_machine_file}`
  - M8, an `init --force` that replaced a changed file, one line per file: `Kept {target} as {kept}`
- `uv run pytest` and `uv run pyright` pass at the end of every task.

## Review Focus

1. **An operator's existing single-file `config.yaml`** (all four machine keys present and no `state_machine`): every command except `init` and `module-test` refuses it with M1 alone. It must not show `_check_whole`'s "lacks state_machine" message or a pydantic dump. Pinned in Task 1.
2. **`swarm init --force` over an edited `machine.yaml`**: the edited states survive as `machine.yaml.bak`. A file the operator never changed gets no `.bak`. Pinned in Task 3.
3. **A `platforms:` block inside a machine file that sets a non-machine key** (e.g. `platforms: {linux: {verification: x}}`): refused with M3, because the check runs after the platform merge. Pinned in Task 1.
4. **A project `.swarm/config.yaml` that sets `states` under `platforms:`**: refused with M7, the same as at top level. Pinned in Task 2.
5. **`state_machine` given as a relative path or with `~`**: a relative path resolves against the central configuration's directory, not the working directory `swarm` was started from. Pinned in Task 1.

---

### Task 1: The central state machine lives in the file `config.yaml` names

**Files:**
- Modify: `src/swarm/config.py`: `MACHINE_KEYS`, `Config.state_machine`, `machine_file`, `_machine_layer`, `load_config`, `_check_whole`, module docstring.
- Create: `defaults/src/swarm_defaults/config/machine.yaml`. It takes the `kinds`, `facts`, `commands` and `states` sections of the included `config.yaml` verbatim, with their comments, under a header comment saying what the file is and that a project's `.swarm/machine.yaml` merges over it state by state.
- Modify: `defaults/src/swarm_defaults/config/config.yaml`. Remove those sections. Add `state_machine: "{config_dir}/machine.yaml"` right after the header, with a comment: the kinds, facts, commands and states that say how items flow are in that file, whose comments explain each construct. Change the header's sentences that list what `init` copies and how a project overrides, so they name both files.
- Modify: `tests/driver.py`: `included_machine()`, `Driver.machine`, `Driver.write_machine`.
- Modify: `tests/bench.py` (`config()` merges `included_machine()`), `tests/test_defaults.py` (`_central` also writes `machine.yaml` beside the file), `tests/test_configuration.py` (call sites below, the reference test).
- Modify: `README.md`: "Configuration reference" (split table), "The copy is the whole configuration" and "The workflow is configuration" (name `machine.yaml` where they name the included `config.yaml`), and the `swarm init` paragraph near line 50 (it copies `machine.yaml` too).

**Interfaces:**
- Produces:
  - `MACHINE_KEYS: tuple[str, ...]`
  - `machine_file(value: Any, central_file: Path) -> Path`. It raises `ConfigError` with M4/M5/M6, or with `state_machine must name a file` when `value` isn't a string.
  - `_machine_layer(path: Path) -> dict[str, Any]`, which is `_layer(path)` with M3 enforced.
  - `included_machine() -> dict[str, Any]` (driver)
  - `Driver.machine: dict[str, Any]`
  - `Driver.write_machine(**overrides: Any) -> None`, which deep-merges into `self.machine` and writes `home/config/machine.yaml`.
- `load_config(central_file, project_folder=None) -> Config` keeps its signature. Its central order: `raw_central` → M1 if any machine key is present → `_check_whole` over required fields minus `MACHINE_KEYS` → `machine_file` → `_machine_layer` → M2 if any machine key is missing → `raw |= machine`, then the existing project merge and null-removal.

- [ ] **Step 1: Write the failing tests** in `tests/test_configuration.py`:
  - `test_the_state_machine_is_read_from_the_file_the_configuration_names(h)`: move `h.home/"config"/"machine.yaml"` to `h.home/"config"/"flows"/"main.yaml"`, then `h.write_central(state_machine="flows/main.yaml")`, `h.new()`, `h.script.write(LEAF)`, propose and run. Assert `h.path(item)[-1] == "merge"`. Repeat with `state_machine="{config_dir}/flows/main.yaml"` and `h.cli("status")` exiting 0.
  - `test_a_central_configuration_holding_the_state_machine_says_how_to_move_it(h)`: write the central file as `h.central` plus `kinds`, `facts`, `commands` and `states` from `included_machine()`, and without `state_machine`. Assert `h.cli("status", expect=1).strip() == "swarm: " + M1` with keys `kinds, facts, commands, states`.
  - `test_the_state_machine_must_name_a_file_not_a_package(h)`: `state_machine="package:swarm_defaults/config/machine.yaml"` gives M4, and `"{project}/m.yaml"` gives M5.
  - `test_a_missing_state_machine_file_is_refused_with_its_path(h)`: delete `machine.yaml`. Expect M6 with the resolved path.
  - `test_a_state_machine_file_holds_only_the_machine(h)`: `h.write_machine(verification="x")` gives M3 with key `verification`. Then put the same key under `platforms: {<sys.platform>: {verification: x}}`, which also gives M3.
  - Rewrite `test_nothing_lies_under_the_central_configuration` to delete `states` and `facts` from `h.machine` and call `h.write_machine()`, expecting `swarm: ` + M2 with `facts, states` (`MACHINE_KEYS` order). Restore them, then keep its `limits` half unchanged.
  - Update `test_a_central_file_from_an_earlier_swarm_says_how_to_upgrade_in_one_message`: `missing = "limits, module_sources, skill_sources, skills, state_machine, verification, worker_environment"`.
  - In `tests/test_defaults.py`: `test_a_state_machine_can_say_what_differs_on_one_platform(tmp_path, monkeypatch)`. Write the machine with `platforms: {plan9: {states: {classify: {visit_limit: 2}}}}`, and assert `load_config(central).states["classify"].visit_limit == 2` under `plan9` and `is None` under `win32`.
- [ ] **Step 2: Run them to see them fail.** Run `uv run pytest tests/test_configuration.py tests/test_defaults.py -k "state_machine or nothing_lies or earlier_swarm"`. Expected: FAIL. `state_machine` isn't a key yet, and the messages differ.
- [ ] **Step 3: Split the included configuration** into `config.yaml` and `machine.yaml` as described under Files. Move the comment lines with their sections, unchanged.
- [ ] **Step 4: Implement the central load in `src/swarm/config.py`.** The interfaces above give the order. `_check_whole` excludes `MACHINE_KEYS` from the required fields it reports. M1 is checked before it, so a single-file configuration gets M1 alone.
- [ ] **Step 5: Update the test helpers and call sites.** `Driver.__init__` reads the copied `machine.yaml` into `self.machine` (with `platforms` popped, as for `central`), and `self.central` no longer holds machine keys. The two `h.write_central(states=…)` calls in the options tests become `h.write_machine(states=…)`. Every `included_configuration()["states"|"facts"|"commands"|"kinds"]` becomes `included_machine()[…]`. `bench.config()` builds `raw` from `{**included_configuration(), **included_machine()}`.
- [ ] **Step 6: Split the README reference.** "Top-level keys" keeps every key except the four machine keys and gains `state_machine` (`The file holding the state machine: a path that may start from {config_dir} or ~, or is relative to this file's directory. Central only.`). A new table "State machine keys" lists `kinds`, `facts`, `commands`, `states` and `platforms`, with the descriptions moved from the old table. In `test_every_construct_the_reference_lists_is_one_core_accepts`, `"Top-level keys"` becomes `_keys(Config) - set(MACHINE_KEYS) | {"platforms"}` and `"State machine keys"` is `set(MACHINE_KEYS) | {"platforms"}`.
- [ ] **Step 7: Run the suite and pyright.** Run `uv run pytest && uv run pyright`. Expected: all pass, 0 errors. Project tests that still put machine keys in `.swarm/config.yaml` pass unchanged, because project merging is untouched in this task.
- [ ] **Step 8: Commit.** `git commit -m "Read the state machine from the file the central configuration names (ADR 0015)"`

### Task 2: A project changes the state machine in `.swarm/machine.yaml`

**Files:**
- Modify: `src/swarm/config.py` (`PROJECT_MACHINE_NAME`, `CENTRAL_ONLY_KEYS += ("state_machine",)`, the project branch of `load_config`)
- Modify: `src/swarm/app.py` (`PROJECT_CONFIG_TEMPLATE`)
- Modify: `tests/driver.py` (`Driver.write_project_machine`)
- Modify: every test that writes machine keys into a project's `.swarm/config.yaml`. Find them with `grep -nE "write_project_config|h\.new\(" tests/*.py`, and look for `states`, `facts`, `commands` or `kinds` in the dict. Known: `tests/test_configuration.py` (about 20), `tests/test_implementation.py:185`, `tests/test_constraints.py:223,226`, `tests/test_status.py:59`.
- Modify: `README.md` (the project paragraph near line 101, the `options: {agent: null}` sentence near line 250, the reference intro near line 364)

**Interfaces:**
- Consumes: `MACHINE_KEYS`, `_machine_layer` (Task 1).
- Produces: `PROJECT_MACHINE_NAME = "machine.yaml"` and `Driver.write_project_machine(machine: dict[str, Any], name: str = "app") -> None`, which writes `project_folder(name)/.swarm/machine.yaml`.
- Project order in `load_config`: `_layer(.swarm/config.yaml)` → refuse `CENTRAL_ONLY_KEYS` (existing message) → M7 if any machine key → `_machine_layer(.swarm/machine.yaml)` if it exists, with no M2 because a project's file is partial → `deep_merge` both over the central raw → the existing null-removal.

- [ ] **Step 1: Write the failing tests** in `tests/test_configuration.py`:
  - `test_a_project_changes_the_state_machine_in_its_own_machine_file(h)`: `h.write_project_machine({"states": {"review": {"skill": "strict-review"}}})` with a `strict-review` project skill. Adapt the existing review-override test at line 117 and assert what it asserts.
  - `test_a_projects_configuration_may_not_hold_the_state_machine(h)`: `h.write_project_config({"verification": PASS, "states": {"expand": {"next": ["grill"]}}})` makes `h.cli("run", "--until-idle", expect=1)` contain M7 with key `states` and both paths. The same dict nested under `platforms: {<sys.platform>: …}` also gives M7.
  - `test_a_project_may_not_choose_its_own_state_machine(h)`: project `state_machine: "{project}/m.yaml"` gives `…: state_machine may only be set in the central configuration`.
  - `test_a_projects_machine_file_holds_only_the_machine(h)`: `h.write_project_machine({"verification": PASS})` gives M3.
- [ ] **Step 2: Run them to see them fail.** Run `uv run pytest tests/test_configuration.py -k "project"`. Expected: the four new tests FAIL.
- [ ] **Step 3: Implement the project branch of `load_config`** in the order given under Interfaces.
- [ ] **Step 4: Migrate the call sites.** Split each dict found under Files: `verification` and other config keys stay in `write_project_config`, and machine keys move to `write_project_machine`. `test_a_completely_different_state_machine_runs_from_configuration_alone` and `_one_skill_machine` (whose `**extra` carries config keys such as `modules`) split the same way.
- [ ] **Step 5: Update the template and README.** `PROJECT_CONFIG_TEMPLATE`'s first sentence becomes: keys here override the central configuration key by key and lists are replaced whole; changes to the state machine go in `machine.yaml` beside this file, which merges over the central state machine state by state. Update the README sentences listed under Files to match.
- [ ] **Step 6: Run the suite and pyright.** Run `uv run pytest && uv run pyright`. Expected: all pass, 0 errors.
- [ ] **Step 7: Commit.** `git commit -m "Let a project change the state machine only in .swarm/machine.yaml"`

### Task 3: `swarm init --force` keeps every file it changes

The state machine the operator edits now lives in `machine.yaml`. Before this task, `--force` kept only `config.yaml.bak`.

**Files:**
- Modify: `src/swarm/init.py`. `_copy` returns what it kept. `_keep` keeps any file. `init` prints M8 per file.
- Modify: `tests/test_init.py`
- Modify: `README.md` (near lines 58 and 270, where `config.yaml.bak` is mentioned)

**Interfaces:**
- Produces: `_copy(included: Included, config_dir: Path, *, force: bool) -> list[tuple[Path, Path]]`, giving the (replaced file, its `.bak`) pairs. `_keep(path: Path) -> Path` keeps the existing error text with `{config}` generalized to the file.
- Rule: with `force`, before overwriting an existing target, compare its bytes with the bytes about to be written (for `config.yaml` that includes the header). If they differ, copy it to `<name>.bak` beside it, over any older one. `config.yaml` is still written last.

- [ ] **Step 1: Write the failing tests** in `tests/test_init.py`:
  - `test_init_force_keeps_an_edited_state_machine_beside_the_copy(home, editor)`: run `swarm("init")`, then write `"states: {mine: {}}\n"` to `config/machine.yaml`. After `swarm("init", "--force")`, `machine.yaml.bak` holds that text, `machine.yaml` matches the included bytes, and the output contains `f"Kept {config/'machine.yaml'} as {config/'machine.yaml.bak'}"`.
  - `test_init_force_keeps_nothing_it_did_not_change(home, editor)`: run `swarm("init")` then `swarm("init", "--force")`. No `*.bak` exists anywhere under `config`, and `"Kept" not in out`.
  - Update `test_init_force_keeps_the_replaced_configuration_beside_the_copy` to expect M8 for `config.yaml` in place of "Kept the configuration it replaced as".
- [ ] **Step 2: Run them to see them fail.** Run `uv run pytest tests/test_init.py -k force`. Expected: the new and updated tests FAIL.
- [ ] **Step 3: Implement the rule** in `_copy` and `init`.
- [ ] **Step 4: Update the README.** `--force` keeps each file it replaces that you had changed as `<name>.bak`.
- [ ] **Step 5: Run the suite and pyright.** Run `uv run pytest && uv run pyright`. Expected: all pass, 0 errors.
- [ ] **Step 6: Commit.** `git commit -m "Keep every file swarm init --force replaces with different content"`
