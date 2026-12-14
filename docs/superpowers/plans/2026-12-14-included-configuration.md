# Included Configuration, Harness and Agents Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Swarm's core knows nothing about the default set. `swarm init` copies the included configuration (the state machine, its skills and the harness's agents) for the operator to own. Every worker runs through one Harness module type. A step chooses its agent through options that the harness module declares.

**Architecture:** Core loses the defaults layer, the Model module type, `runs_on` and the fixed list of required module types. It gains `swarm init`, `package:` module sources, per-run module `options:` with an optional `check_options` hook, a `path` setting type, and per-step `models`/`thinking`/`options`. The default set becomes the `swarm-defaults` distribution in `defaults/`. It ships the `swarm` launcher, which hands core the tree to copy, along with the pi module's agents and subagents.

**Tech Stack:** Python 3.13, pydantic 2, PyYAML, pytest, pyright, a uv workspace with hatchling builds, and Node for the Pi extension.

**Spec:** `docs/adr/0012-the-default-set-is-a-copy-not-a-layer.md`, `docs/adr/0013-every-worker-runs-through-the-harness.md`, `docs/adr/0014-agents-belong-to-the-harness.md`, `GLOSSARY.md` (Harness, Agent, Worker, Module type). The plan also carries out the grilling decisions recorded there: Version Control is always required, and every other module type is required only when used; step `models:` is an ordered list; model choice runs from the step, then the config's `skills:`, then `default_model`; agent files never name a model; a skill's tools are the ceiling; subagents are one level deep, one at a time, within the worker's slot and time limit.

## Global Constraints

- No file under `src/swarm/` may name `swarm_defaults`, `swarm-defaults`, a default state, skill, fact, agent or module (`pi`, `git`, `searxng`, …), apart from `src/swarm/testing/` fakes. Check: `grep -rnE "swarm_defaults|swarm-defaults|\{defaults\}|SWARM_DEFAULTS" src/swarm` prints nothing.
- Module type key: `harness`. Constants and types: `HARNESS`, protocol `Harness`, request `HarnessRequest`. The words `agent` and `model` survive only as the Agent concept (pi's personas) and as model *choice* (`models:`, `default_model`, `model_servers`).
- The included tree lives at `defaults/src/swarm_defaults/config/`: `config.yaml`, `skills/*.md`, and `modules/pi/agents/*.md`. Module code lives at `defaults/src/swarm_defaults/modules/`.
- Copy that is fixed:
  - Missing central configuration: `` no configuration at {path}; run `swarm init` to start from the included one ``
  - `init` copied: `Copied the included configuration ({name} {version}) to {config_dir}`
  - `init` found an existing file: `{path} already exists; opening it. Use --force to replace it with the included configuration.`
  - First line written into the copied `config.yaml`: `# Copied by swarm init from {name} {version}. This copy is your configuration: edit it here.`
  - No included set: `` this swarm has no included configuration to copy; write {path} yourself ``
- Retired keys fail with a message naming what replaced them:
  - `runs_on` in a skill: `every worker runs through the harness; remove runs_on`
  - `model`/`thinking` in a skill: `a skill does not choose its model; set models/thinking on the step or under skills: in the configuration`
  - module type `agent`: `the agent module type is now harness`
  - module type `model`: `the model module type is gone; every worker runs through the harness`
  - `{defaults}` in a source: `{defaults} is gone; name an installed package's directory as package:<package>/<path>`
- The suite (`uv run pytest`) and `uv run pyright` pass at the end of every task.

## Review Focus

1. **Re-running `swarm init --force` over a copy the operator has extended** (extra skills, extra agents): it replaces the files that are in the included tree, and leaves the operator's other files alone. Pinned in Task 8.
2. **`$VISUAL`/`$EDITOR` with arguments (`code --wait`) or naming a missing program**: the command is split as a shell would split it. If the editor can't start, the copy is still made, the path is printed, and the exit code is 0. Pinned in Task 8.
3. **An operator's existing pre-change configuration** (a `harness`-less `modules:` with `agent:`/`model:`, `{defaults}` sources, a project skill with `runs_on`): refused at load with the replacement named, never a pydantic dump. Pinned in Tasks 1, 2, 3 and 7.
4. **A step's `models:` list when every listed model's servers are busy**: the worker waits for the first slot freed on any of them, and runs on the first listed model that server serves. An undeclared name is refused at load. Pinned in Task 3.
5. **A project's `.swarm/config.yaml` overriding a state with `options: {agent: …}` naming an agent the harness lacks**: refused when the project is checked, with the harness's own message, before any worker runs. Pinned in Task 5, with the real pi module in Task 6.

---

### Task 1: Rename the Agent module type to Harness

Mechanical rename, no behaviour change. The test driver class is renamed too, so that "Harness" means only the module type.

**Files:**
- Modify: `src/swarm/modules/contracts.py` (`AGENT`→`HARNESS = "harness"`, `Agent`→`Harness`, `AgentRequest`→`HarnessRequest`, `CONTRACT_VERSIONS`, `REQUIRED_TYPES`, docstrings), `src/swarm/modules/registry.py`, `src/swarm/workers.py`, `src/swarm/project.py`, `src/swarm/config.py`, `src/swarm/skills.py` (`RunsOn = Literal["harness", "model"]`), `src/swarm/contracts/plugin.py`
- Rename: `src/swarm/contracts/test_agent.py` → `test_harness.py`; `src/swarm/testing/modules/fake-agent/` → `fake-harness/` (`fake_harness.py`, `name: fake-harness`, `provides: {harness: 1}`)
- Modify: `src/swarm_defaults/modules/pi/module.yaml` (`provides: {harness: 1}`), pi docstrings and tests, `src/swarm_defaults/config.yaml` (`modules: {harness: {module: pi}}`), every default skill's `runs_on: agent` → `runs_on: harness`
- Rename: `tests/harness.py` → `tests/driver.py`, class `Harness` → `Driver` (fixture name `h` unchanged)
- Modify: every test importing from `harness`; `README.md` (Agent → Harness)
- Test: `tests/test_configuration.py`

**Interfaces:**
- Produces: `HARNESS`, `Harness`, `HarnessRequest`, `fake-harness`, and `tests/driver.py::Driver`. Every later task uses these names.

- [ ] **Step 1: Write the failing test** `test_the_old_agent_module_type_is_refused_with_its_new_name` in `tests/test_configuration.py`. It writes a central config with `modules: {agent: {module: fake-harness}}`, runs `h.cli("status", expect=1)`, and asserts `"the agent module type is now harness"` is in the output.
- [ ] **Step 2: Run it to see it fail.** Run `uv run pytest tests/test_configuration.py -k old_agent`. Expected: FAIL (`fake-harness` doesn't exist, or the message differs).
- [ ] **Step 3: Implement the rename.** Find every occurrence with `grep -rnwi "agent" src tests README.md`, and change only the module-type uses. `Config._module_types` raises the retired-key message (Global Constraints) for `agent`.
- [ ] **Step 4: Run the whole suite and pyright.** Run `uv run pytest && uv run pyright`. Expected: all pass, 0 errors.
- [ ] **Step 5: Commit.** `git add -A && git commit -m "Rename the Agent module type to Harness"`

---

### Task 2: Every worker runs through the harness

**Files:**
- Modify: `src/swarm/modules/contracts.py`:
  - remove `MODEL`, `Model`;
  - fold `ModelRequest` into `HarnessRequest` (one TypedDict);
  - `HarnessRequest.working_copy` is the scratch directory when the skill has none.
- Modify: `src/swarm/skills.py`:
  - drop `runs_on`, `RunsOn` and `Skill.runs_on`;
  - make `working_copy` required (`none|base|item|branch`); a `none` skill may have tools that need no repository (`search_web`, module tools) but not `read_files`/`edit_files`/`run_commands`;
  - `runs_on` in a skill is refused with its retired-key message.
- Modify: `src/swarm/workers.py` (one `_call` path through `HARNESS`; `db.start_run(..., runs_on=<the harness module's name>, ...)`), `src/swarm/modules/registry.py` overloads, `src/swarm/config.py` (module type `model` refused with its message)
- Delete: `src/swarm/contracts/test_model.py`, `src/swarm/testing/modules/fake-model/`, `src/swarm_defaults/modules/openai/`
- Modify: `src/swarm/testing/modules/fake-harness/fake_harness.py`, which now also serves the former model-call skills from the same script. Delete its fake-model branches from `tests/driver.py` (`profiles`, `modules`).
- Modify: `src/swarm_defaults/skills/{classify,consequential,blind-answer,match-answer}.md` (`working_copy: none`, no `runs_on`); every other default skill drops `runs_on`
- Modify: `src/swarm/activity.py`, `src/swarm/cli.py` (history prints the harness module name where it printed `agent`/`model`)
- Test: `tests/test_worker_runs.py`, `tests/test_configuration.py`, `src/swarm_defaults/modules/pi/tests/test_pi.py`

**Interfaces:**
- Consumes: Task 1 names.
- Produces: `Skill(name, path, instructions, tools, time_limit, working_copy)` (no `runs_on`, `model`, `thinking` after Task 3). `HarnessRequest` keys: `run_id, context, instructions, inputs, feedback, schema, time_limit, server, model, tools, bridged_tools, tool_bridge, working_copy, scratch, command_prefix, environment`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_skill_without_a_working_copy_runs_through_the_harness_in_its_scratch_directory` (test_worker_runs). The fake harness records the request, and the test asserts `request["working_copy"] == request["scratch"]`.
  - `test_a_skill_naming_runs_on_is_refused`.
  - `test_the_old_model_module_type_is_refused`.
  - `test_history_names_the_harness_that_ran_each_worker`: a run event's `runs_on == "fake-harness"`.
  - In pi's `test_pi.py`, `test_a_skill_with_no_tools_and_no_working_copy_runs_in_scratch`.
- [ ] **Step 2: Run them to see them fail.** Run `uv run pytest tests/test_worker_runs.py tests/test_configuration.py src/swarm_defaults/modules/pi`. Expected: FAIL.
- [ ] **Step 3: Implement.** Remove `MODEL` from `REQUIRED_TYPES`; Task 4 removes the tuple entirely.
- [ ] **Step 4: Run the whole suite and pyright.** Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Run every worker through the harness; remove the Model module type (ADR 0013)"`

---

### Task 3: A step chooses its models

**Files:**
- Modify: `src/swarm/config.py`. `Step` and `StateDef` gain `models: list[str]` (a single string is accepted and becomes a one-item list) and `thinking: str | None`. `StateDef.work()` carries both into its one-step shorthand. `validate_config` refuses a name that is not in `models:`. Also remove the code-side `default=` values of `Limits` and `ModelServer.slots` (every field required; the default `config.yaml` already sets every limit, so add `slots: 1` to any example).
- Modify: `src/swarm/skills.py` (`model`/`thinking` in front matter refused with the retired-key message; `time_limit` required)
- Modify: `src/swarm/workers.py`:
  - `_choose_models(config, step, skill) -> list[_ModelChoice]`: `step.models`, else `config.skills[skill].model`, else `default_model`;
  - thinking comes from `step.thinking`, then `config.skills[skill].thinking`, then the model's `thinking`;
  - `_server` takes the first listed model with a free slot (`ServerPool.try_acquire` per model in order), otherwise blocks on the union of their servers, and the run uses the first listed model that the acquired server serves;
  - `first_servers` returns that union, in list order.
- Modify: `src/swarm_defaults/skills/*.md` (drop any `model:`/`thinking:`)
- Test: `tests/test_worker_runs.py`, `tests/test_configuration.py`

**Interfaces:**
- Produces: `Step.models: list[str]`, `Step.thinking: str | None` (Task 9 uses them in the default config). `first_servers(project, state) -> list[str] | None` keeps its signature.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_step_runs_on_the_first_of_its_models_with_a_free_slot`: two servers with `slots: 1`, models `big` on `a` and `small` on `b`, a step with `models: [big, small]`, server `a` held through `ServerPool`. The run's `model == "small"`.
  - `test_a_step_whose_models_are_all_busy_waits_for_the_first_freed_and_uses_the_model_it_serves`.
  - `test_a_step_naming_an_undeclared_model_is_refused`.
  - `test_a_steps_models_outrank_the_skills_setting_which_outranks_the_default_model`.
  - `test_a_skill_naming_its_model_is_refused`.
  - `test_a_limit_left_out_of_the_configuration_is_refused`: deleting `limits.visit_limit` from the central config gives exit 1 naming `visit_limit`.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the whole suite and pyright.** Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Let a step choose its models in order of preference"`

---

### Task 4: Required module types follow from the machine

**Files:**
- Modify: `src/swarm/modules/contracts.py` (remove `REQUIRED_TYPES`/`OPTIONAL_TYPES`; keep `ALL_TYPES`)
- Modify: `src/swarm/config.py` (`validate_config` requires only `version_control`), `src/swarm/modules/registry.py` (no required-type check)
- Modify: `src/swarm/actions.py`. Each action class gets `needs: tuple[str, ...]`: `record_change`, `verify` and `merge_branch` need `version_control`, and the rest need `()`. `publish`/`await_merge` keep using Code Hosting only when it is there.
- Modify: `src/swarm/engine.py`. `validate_project` adds `required_module_types(project) -> dict[str, str]` (type → what needs it): `version_control`, plus `harness` if any step runs a skill, plus `web_search` if any skill a step runs lists `search_web`, plus the `needs` of every action a step names. Each missing type is refused with `module type {t} is required by {what} but no module is configured for it`, where `what` names the first state/skill/action needing it.
- Modify: `GLOSSARY.md` is already done. Update the module type list in `README.md`.
- Test: `tests/test_configuration.py`

**Interfaces:**
- Produces: `required_module_types(project: ProjectContext) -> dict[str, str]` (type → what needs it), in `src/swarm/engine.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_machine_with_no_web_research_runs_without_web_search`: a project config replacing the machine with one skill state whose skill has no `search_web`, and `modules: {web_search: null}`. `h.run()` completes the item.
  - `test_a_skill_with_search_web_requires_web_search`: same, with the tool. `run` exits 1 with `module type web_search is required by skill`.
  - `test_version_control_is_required_by_every_machine`.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the whole suite and pyright.** Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Require a module type only when the state machine uses it"`

---

### Task 5: Modules declare per-run options; a step gives them

**Files:**
- Modify: `src/swarm/modules/manifest.py`. `Manifest.options: dict[str, SettingSpec]`; type `secret` is not allowed for an option.
- Modify: `src/swarm/config.py`. `Step.options: dict[str, Any]` and `StateDef.options`, carried by `work()`. Options belong only on a skill step: an action step with `options` is refused.
- Modify: `src/swarm/modules/contracts.py`:
  - `HarnessRequest.options: dict[str, Any]`, the step's options, as given;
  - optional protocol `ChecksOptions` with `check_options(self, options: Data) -> list[str]`, "every problem with these options; empty if none".
- Modify: `src/swarm/modules/loader.py` (`validate_options(md, where, options)` reusing `_check_value`), `src/swarm/engine.py` (`validate_project`: for each skill step, validate its options against the harness's manifest, then call `check_options` if the harness instance has it; refuse with `state {s!r}: {problem}`), `src/swarm/workers.py` (pass `step.options`)
- Modify: `src/swarm/testing/modules/fake-harness/` (`options: {agent: {type: string}}`, setting `agents: {type: list, default: []}`, `check_options` returning `["no agent named {a!r}"]` for an unknown one; it records the options it was given)
- Modify: `src/swarm/contracts/test_harness.py` (a harness that declares options must accept a request carrying them)
- Test: `tests/test_configuration.py`

**Interfaces:**
- Produces: `Step.options`, `HarnessRequest["options"]`, `ChecksOptions.check_options`, and the manifest `options:` key. Task 6 implements them for pi.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_steps_options_reach_the_harness`.
  - `test_an_option_the_harness_does_not_declare_is_refused`.
  - `test_an_option_of_the_wrong_type_is_refused`.
  - `test_the_harness_refuses_options_it_cannot_honour_before_anything_runs`: a project config overrides a state with `options: {agent: ghost}`, and `run` exits 1 with `no agent named 'ghost'` (Review Focus 5).
  - `test_an_action_step_with_options_is_refused`.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the whole suite and pyright.** Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Let modules declare per-run options and check them at load (ADR 0014)"`

---

### Task 6: Pi runs agents and dispatches subagents

**Files:**
- Modify: `src/swarm/modules/manifest.py`. New setting type `path`: a string where `{config_dir}` is replaced and `~` expanded.
- Modify: `src/swarm/modules/loader.py`. `resolve_settings(..., config_dir: Path | None)` and `load_module(..., config_dir=None)` resolve `path` settings. `ModuleLibrary(sources, config_dir)` in `src/swarm/modules/registry.py` passes it through from `app.py`.
- Modify: `src/swarm_defaults/modules/pi/module.yaml` (setting `agents: {type: path, description: …}`; `options: {agent: {type: string}}`) and `pi_module.py`:
  - **Agent file format.** An agent is `<agents>/<name>.md` with front matter `description`, an optional `tools` (pi tool names, a subset of `TOOL_MAP` values) and an optional `agents` (subagent names). The body is the persona. `model` in an agent's front matter is refused.
  - **`check_options(options)`.** It returns problems for:
    - a missing or invalid agent file;
    - a subagent that is missing;
    - a subagent that itself lists `agents` (one level only);
    - any `model` key.
  - **Running a worker as an agent.** The system prompt is persona, then a blank line, then the skill instructions, then the report sentence. Native tools are the request's mapped tools intersected with the persona's `tools` (if it gives any). The dispatch tool is offered when the persona lists `agents`.
- Modify: `src/swarm_defaults/modules/pi/swarm-extension.js`. It registers `dispatch_agent({agent, task})` when `SWARM_SUBAGENTS` names a JSON file of `{name: {prompt, tools}}`. Calls are serialized by one promise chain, so only one subagent runs at a time. Each starts the same pi command (`SWARM_PI_COMMAND`, JSON) with the worker's provider and model, `--mode json -p`, `--no-extensions`, the subagent's persona as system prompt and its tools. A subagent's tools are those its file names (or the worker's native tools) intersected with the worker's native tools, never bridged tools. The call returns the child's last assistant text. Children die with the worker's process group.
- Test: `src/swarm_defaults/modules/pi/tests/test_pi.py`, `tests/run_extension.mjs`, `tests/test_module_loading.py`

**Interfaces:**
- Consumes: Task 5's `options`/`check_options`.
- Produces: the agent file format above, used by Task 9's default agents; setting type `path`.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_path_setting_is_resolved_against_the_central_configuration_directory` (test_module_loading).
  - pi `test_a_worker_runs_as_its_agent_with_the_persona_before_the_instructions`.
  - pi `test_an_agent_narrows_the_skills_tools_and_never_widens_them`.
  - pi `test_check_options_refuses_a_missing_agent_a_model_and_a_second_level_of_subagents` (three problems, one per case).
  - pi `test_a_persona_listing_subagents_is_given_the_dispatch_tool`.
  - extension test in `run_extension.mjs`: `dispatch_agent` runs two concurrent calls one after the other (a stand-in command that records start/end times), and passes the subagent's tools.
- [ ] **Step 2: Run them to see them fail.** Run `uv run pytest src/swarm_defaults/modules/pi tests/test_module_loading.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the pi tests, the whole suite and pyright.** Expected: all pass. `test_real_pi.py` is skipped when `pi` is absent, as today.
- [ ] **Step 5: Commit.** `git commit -am "Run pi workers as agents that may dispatch subagents (ADR 0014)"`

---

### Task 7: The central configuration is the whole configuration

The defaults layer goes, and module sources may name an installed package. The default set still sits at `src/swarm_defaults` for this task only. Task 8 moves it.

**Files:**
- Modify: `src/swarm/config.py`:
  - delete `DEFAULTS_ENV`, `defaults_dir`, `default_configuration`;
  - `raw_central(central_file)` is `_layer(central_file)`, and raises `ConfigError` with the missing-configuration copy when the file is absent;
  - `source_dirs` knows `{config_dir}` and `{project}` only;
  - a source starting `package:` is `importlib.resources.files(<package>) / <rest>`, with an unknown package refused as `no installed package {name!r}`;
  - `{defaults}` is refused with its retired-key message.
- Modify: `src/swarm_defaults/config.yaml`:
  - `skill_sources: ["{config_dir}/skills", "{project}/.swarm/skills"]`;
  - `module_sources: ["package:swarm_defaults/modules"]`;
  - the header no longer speaks of being overridden.
- Modify: `src/swarm/cli.py`. `new` no longer tolerates a broken or missing configuration: every command but `init` and `module-test` fails with the configuration's error.
- Modify: `tests/driver.py`. `Driver.__init__` builds the central configuration by reading the included `config.yaml` (via `importlib.resources.files("swarm_defaults")`, since the tests may know the default set) and deep-merging its overrides. It copies the included `skills/` into `home/config/skills`. `module_sources` becomes `["package:swarm_defaults/modules", FAKES_DIR]`.
- Rewrite: `tests/test_defaults.py`. The `SWARM_DEFAULTS` and `{defaults}` tests go. The source-naming and platform tests stay, with `package:` sources.
- Test: `tests/test_defaults.py`, `tests/test_configuration.py`

**Interfaces:**
- Produces: `raw_central(central_file: Path) -> dict` (raises when the file is absent). `source_dirs(sources, config_dir=None, project=None)` keeps its signature with the `package:` form.

- [ ] **Step 1: Write the failing tests:**
  - `test_without_a_configuration_every_command_but_init_says_to_run_init`: delete the central file. `status` exits 1 with the exact copy.
  - `test_a_module_source_may_name_an_installed_packages_directory`.
  - `test_a_source_naming_an_unknown_package_is_refused`.
  - `test_the_defaults_placeholder_is_refused_with_what_replaced_it`.
  - `test_nothing_lies_under_the_central_configuration`: a central config without `states:` is refused as invalid rather than filled in.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the whole suite, pyright, and the grep from Global Constraints.** The grep may still print the `src/swarm_defaults` paths until Task 8; it must print nothing for `src/swarm`.
- [ ] **Step 5: Commit.** `git commit -am "Make the central configuration the whole configuration (ADR 0012)"`

---

### Task 8: The default set is its own distribution, and `swarm init` copies it

**Files:**
- Move: `src/swarm_defaults/` → `defaults/src/swarm_defaults/`. Within it, `config.yaml` and `skills/` move under `config/`, and `config/modules/pi/agents/` is created (empty `.gitkeep` until Task 9).
- Create: `defaults/pyproject.toml`:
  - name `swarm-defaults`, version `0.1.0`;
  - depends on `swarm`, with `[tool.uv.sources] swarm = {workspace = true}`;
  - `[project.scripts] swarm = "swarm_defaults:main"`;
  - wheel package `src/swarm_defaults`.
- Modify: `pyproject.toml`:
  - drop `[project.scripts]` and `src/swarm_defaults` from the wheel;
  - `[tool.uv.workspace] members = ["defaults"]`, with `swarm-defaults` added to the `dev` group via `[tool.uv.sources] swarm-defaults = {workspace = true}`;
  - testpaths `defaults/src/swarm_defaults/modules`;
  - pyright `include` adds `defaults/src`.
- Modify: `defaults/src/swarm_defaults/__init__.py`:
  - `main() -> int` calls `swarm.cli.main(included=Included(config=<this dir>/"config", name="swarm-defaults", version=importlib.metadata.version("swarm-defaults")))`;
  - its docstring says that `swarm init` copies `config/` and that the operator edits the copy.
- Create: `src/swarm/init.py`:
  - `@dataclass(frozen=True) class Included: config: Path; name: str; version: str`;
  - `init(paths: Paths, included: Included | None, *, force: bool, open_editor: Callable[[Path], bool]) -> str` returns the line to print;
  - `diff(paths, included) -> str` gives one unified diff per file of the included tree against the copy, headed by `copied from {recorded}; installed is {name} {version}`;
  - `editor_command(path: Path) -> list[str]` is `shlex.split($VISUAL or $EDITOR) + [path]`, else `open -t` (darwin), `xdg-open` (linux), `cmd /c start ""` (win32);
  - copying writes every file of `included.config`, preserving relative paths, overwriting only with `force`, and never deleting other files. The header line goes into `config.yaml`.
- Modify: `src/swarm/cli.py`:
  - `main(argv=None, included: Included | None = None)`;
  - subcommand `init` with `--force` and `--diff`; `init` is in `BUILTIN_COMMANDS`;
  - when the editor can't start, print the path and still exit 0.
- Modify: `tests/driver.py`:
  - `cli()` passes `included=INCLUDED` (built from `importlib.resources.files("swarm_defaults")/"config"`);
  - `__init__` runs `init` with `VISUAL` set to a no-op command, then merges its overrides into the copied file, replacing the Task 7 reading.
- Create: `tests/test_init.py`
- Modify: `README.md` (install `swarm-defaults`; first run is `swarm init`; what it copies and how to see upstream changes), `defaults/src/swarm_defaults/config/config.yaml` header (says that `swarm init` copies it to the central configuration directory, and that the copy is the one to edit)

**Interfaces:**
- Produces: `swarm.init.Included`, and `swarm.cli.main(argv: list[str] | None = None, included: Included | None = None) -> int`.

- [ ] **Step 1: Write the failing tests** in `tests/test_init.py`:
  - `test_init_copies_the_included_tree_and_opens_the_configuration`: the editor stub records its argv, which ends with the config path.
  - `test_the_copy_records_where_it_came_from`: the first line equals the header copy.
  - `test_init_leaves_an_existing_configuration_alone_and_opens_it`.
  - `test_init_force_replaces_included_files_and_keeps_the_operators_own` (Review Focus 1).
  - `test_init_diff_shows_what_changed_upstream_without_changing_anything`.
  - `test_an_editor_with_arguments_is_split_like_a_shell_would` (Review Focus 2).
  - `test_an_editor_that_cannot_start_still_leaves_the_copy_and_exits_zero` (Review Focus 2).
  - `test_init_without_an_included_set_says_to_write_the_file` (exact copy).
  - `test_the_copied_configuration_runs_an_item_end_to_end`: a `Driver` with no overrides except fakes runs `LEAF` to done.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Move the default set and implement** the Interfaces above. Run `uv sync` after the pyproject changes.
- [ ] **Step 4: Run the whole suite, pyright, and the Global Constraints grep.** The grep must now print nothing. Also run `uv run swarm --help`, which should list `init`.
- [ ] **Step 5: Commit.** `git add -A && git commit -m "Ship the default set as its own distribution, copied by swarm init (ADR 0012)"`

---

### Task 9: The included configuration is the worked example, with agents

**Files:**
- Create: `defaults/src/swarm_defaults/config/modules/pi/agents/`. These are proposed and need the operator's confirmation before they're written; see the hand-off note:
  - `coder.md`: implements changes; dispatches `scout`;
  - `reviewer.md`: read-only critic; tools `read, grep, find, ls`; dispatches `scout`;
  - `researcher.md`: establishes facts with checked quotes;
  - `scout.md`: read-only codebase recon; subagent only.
- Modify: `defaults/src/swarm_defaults/config/config.yaml`:
  - a `profiles: {pi: {default: {agents: "{config_dir}/modules/pi/agents"}}}` entry;
  - `options: {agent: …}` on `code` (coder), `review`/`grill-arch`/`grill` (reviewer) and `research-code`/`research-web` (researcher);
  - commented examples of `model_servers` (with `slots`), `models`, a step's `models: [large, small]` and `thinking`;
  - every construct explained where it is first used, including `creates`, `files_first`, `records_origin`, `write_files`, `depth_limited`, `visits_below`, YAML anchors, `options` and `models`.
- Modify: `README.md`:
  - "The workflow is configuration": the copy, Harness, agents, step `models`/`options`;
  - a new "Configuration reference" section listing every requirement kind, every action with its `with:` keys and `needs`, every fact type, every step/state key and every module manifest key, including `options` and the `path` setting type.
- Modify: `docs/adr/0009-nothing-in-the-machine-is-special.md`, only where it lists module types (no decision changes).
- Test: `tests/test_init.py`, `tests/test_default_flow.py`

**Interfaces:**
- Consumes: Task 6's agent format, Task 3's `models`, Task 5's `options`.

- [ ] **Step 1: Write the failing tests:**
  - `test_every_agent_the_included_configuration_names_exists_and_passes_pis_check`: loads the copied config with the real pi module's `check_options`, without starting pi.
  - `test_every_construct_the_reference_lists_is_one_core_accepts`: parses the README reference's requirement and action names, and compares them with `swarm.machine.CHECK_NAMES` and `swarm.config.ACTIONS`, so the reference can't drift.
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Write the agents, the configuration's comments and the README sections.**
- [ ] **Step 4: Run the whole suite and pyright.** Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Make the included configuration the worked example, with pi's agents"`
