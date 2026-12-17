# Swarm

Swarm runs agentic workers through a software workflow: requests are expanded, then
decomposed until each piece is small and well defined. It is built for local models: each
worker does one narrow job, each result is validated against a schema, each research finding
is checked against its source, and nothing reaches your main branch without you.

Terms are defined in [GLOSSARY.md](GLOSSARY.md); hard-to-reverse decisions are in
[docs/adr/](docs/adr/).

## Prerequisites

- Python 3.13+ and [uv](https://docs.astral.sh/uv/).
- **git**.
- **Pi** for workers, which needs **Node.js 22.19+**: install Node, then
  `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`. Check with `pi --version`.
- **A model server** with an OpenAI-compatible API and native tool calling.
- **SearXNG** for web search, with JSON output on (`search: {formats: [html, json]}`).
- **bubblewrap** (`bwrap`), Linux only, to confine workers. See [Linux sandbox](#linux-sandbox).
- Optional: a GitHub token (environment variable or `gh` login) for the GitHub module.

Each of these is a module and can be swapped for another; see [Modules](#modules).

## Install

From the top of this checkout, and again after every pull:

```sh
./install.sh
```

It runs `uv tool install --reinstall ./defaults`. A plain `uv tool install` after a pull keeps
the old code, because the version number does not change between commits. Restart any
`swarm run` afterwards; the script lists the ones still running.

Then copy the included configuration and open it in your editor:

```sh
swarm init
```

The copy is yours; nothing upstream changes it. `swarm init --diff` shows what a newer
version would change in it. `swarm init --force` copies the included files again, keeping
each one you changed as `<name>.bak`.

## Configure

The central configuration is `config.yaml` in `~/.config/swarm/` (Linux),
`~/Library/Application Support/swarm/` (macOS) or `$SWARM_HOME/config/`, plus the state
machine it names, `machine.yaml`. Fill in each place marked `FILL IN`, editing the keys
already there rather than adding second copies (a repeated key is refused):

```yaml
model_servers:
  desk:   {url: http://desk.local:8080/v1, slots: 1}
  laptop: {url: http://localhost:8080/v1, slots: 1, api_key: {env: LAPTOP_KEY}}
models:
  qwen: {id: qwen4-35b-a3b, servers: [desk, laptop], context_window: 32768}

profiles:
  pi: ...                                       # as copied
  bubblewrap: {default: {expose: [~/.pi, ~/.nvm]}}   # Linux: see Linux sandbox
  searxng: {default: {url: http://localhost:8888}}
```

- **Models.** A worker runs on its step's `models`, else the skill's `skills:` setting, else
  `default_model`, else any declared model, whichever has a free server slot first.
- **Capacity.** Each server runs `slots` workers at once.
- **Secrets** are named by where they come from, never written: `{env: NAME}`, or a login such
  as `{login: gh}` where a module supports it.
- **Workers see no credentials.** They get only `PATH`, `HOME`, the locale and the temporary
  directory; name others with `worker_environment: [NODE_OPTIONS]`.

Each project's `.swarm/config.yaml` overrides the central file key by key, and its
`.swarm/machine.yaml` overrides the state machine state by state. Set at least the command
that proves a change works:

```yaml
verification: uv run pytest
```

`swarm run` checks the configuration before it starts and refuses, saying what to fix,
rather than letting an item stall.

## Linux sandbox

On Linux, workers run inside bubblewrap with your home directory replaced by an empty one,
so they cannot read your files. Programs installed under your home vanish with it, and Pi and
Node (through nvm) usually are. Two things must hold:

1. **The sandbox shows their directories.** Find them, then list the top folder of each
   under `expose` (read-only):

   ```sh
   readlink -f "$(which pi)" "$(which node)"
   # /home/you/.pi/agent/bin/pi                      -> expose ~/.pi
   # /home/you/.nvm/versions/node/v26.15.0/bin/node  -> expose ~/.nvm
   ```

2. **`swarm run` has them on its `PATH`.** Workers inherit the `PATH` of the process that
   runs `swarm run`. nvm only sets it in interactive shells, so for a service set `PATH` in
   its definition. Check with `which pi node && swarm run`.

`swarm run` runs `pi --version` in the sandbox before it starts. If that fails it refuses,
naming what is missing or hidden:

```text
swarm: project 'app': the harness does not start the way a worker's will: `pi --version` failed:
bwrap: execvp pi: No such file or directory; /home/you/.pi/agent/bin/pi is under your home
directory, which the sandbox hides from workers: add ~/.pi to `expose` in the bubblewrap profile
```

Fix it, restart `swarm run`, and `swarm retry <item>` anything that stalled before.

## Use

```sh
swarm new myapp                        # create and register a project
swarm propose myapp "add a dark mode"  # propose work in plain language
swarm research myapp "which charting library suits us?"
swarm run                              # run the orchestrator (foreground)
swarm status                           # items, stalls and what waits for you (! needs you)
swarm answer myapp#12 --option 2       # or --text "my own answer"
swarm history myapp#7                  # why an item went where it did, with worker logs
swarm retry myapp#7 | swarm reject myapp#7 | swarm impact myapp#7 5
swarm remove myapp                     # unregister; --delete-folder deletes the folder too
```

Items are numbered per project (`myapp#7`); inside a project's folder the number alone
works. `swarm run` prints what happens as it happens:

```text
14:02:07  myapp #1  classify started on desk with qwen (pi, attempt 1)
14:02:09  myapp #1  classify ok after 2.1s
14:02:09  myapp #1  classify -> expand (after classify)
14:03:40  myapp #2  stalled: research-web failed 3 times; last error: Pi exited with code 1: ...
14:05:12  myapp #2  retry: cleared by the operator
```

When a top-level item is finished, Swarm opens a pull request for its integration branch
(without Code Hosting, it leaves branch `swarm/<number>`). Once you merge it, the item is done.

### Web UI

Off until `config.yaml` has a `web` key:

```yaml
web: null                                                          # off
web: {host: 127.0.0.1, port: 8377}                                 # this computer only
web: {host: 0.0.0.0, port: 8377, token: {env: SWARM_WEB_TOKEN}}    # reachable from elsewhere
```

`swarm run` then serves it and prints its address. It shows what needs you first (`/`), each
project as a tree or a board (`/project?name=<name>`, with `&view=board`), and each item's
facts and worker runs (`/item?project=<name>&n=<number>`), and it can do everything the
command line can. Pages update within seconds. The older `/p/<name>` addresses are not
redirected. `install.sh` builds the UI first, which needs npm (Node.js 22.19+, as Pi does).

Anyone who reaches it acts as you. A non-loopback host needs a long random token
(`python -c "import secrets; print(secrets.token_urlsafe(32))"`). It serves plain HTTP: on a
network that is not yours, put it behind a TLS proxy that passes the `Host` header through.

Developing the web UI:

```sh
(cd web && npm ci && npm run build)   # build into src/swarm/web/static/
(cd web && npm test)
uv run python tests/web_demo.py       # serve sample data to look at
```

`npm run dev` cannot reach Swarm's API (a static export has no proxy), so check UI work by rebuilding and running the demo.

## The workflow is configuration

Nothing in Swarm's code knows a state, skill, fact, command, agent or module. The included
[config.yaml](defaults/src/swarm_defaults/config/config.yaml) and
[machine.yaml](defaults/src/swarm_defaults/config/machine.yaml) are a worked example, with
each construct explained where it is first used; the
[Configuration reference](#configuration-reference) lists them all.

- **States** list their work (skills, or actions such as `verify` and `merge_branch`), the
  states they may lead to, and requirements built from named checks.
- **Facts** are defined once, with a type; a worker's result schema is built from the facts
  its step writes.
- **Questions and research are items.** Expansion uses only the request, findings and
  settled answers, and requests research for anything else, for up to 5 rounds (ADR 0011).
- **Commands** such as `propose`, `answer` and `reject` create an item, set a fact on one, or
  move one.
- **Constraints and preferences** are checked against main and in-flight work; conflicting
  in-flight work waits for them (ADR 0010).

A project can override one state, or the central machine can be replaced whole.

### Skills

A skill is a Markdown file: front matter with its tools (`read_files`, `edit_files`,
`run_commands`, `search_web`, or a module's), `time_limit` and `working_copy`, then the
instructions. A skill never chooses its model. Skills come from the `skill_sources`
directories, by default `{config_dir}/skills` then `{project}/.swarm/skills`; a later file of
the same name wins.

### Harness and agents

Every worker runs through the Harness, Pi by default (ADR 0013). A step may run its worker as
an agent, a persona that may dispatch subagents one level deep (ADR 0014). Pi's agents are
the files in `modules/pi/agents/` beside your configuration:

| Agent | Runs the skills of | Pi tools it keeps | Dispatches |
| --- | --- | --- | --- |
| coder | `code` | all the skill gives | scout |
| reviewer | `review`, `grill` | read, grep, find, ls | scout |
| architect | `grill-arch`, `spec`, `decompose` | read, grep, find, ls | scout |
| researcher | `research-code`, `research-web` | all the skill gives | none |
| scout | none: only a subagent | read, grep, find, ls | none |

An agent's tools can only narrow its skill's tools. Agents never name a model. Add your own
beside these; a project cannot.

### How a step runs its worker

```yaml
code:
  steps:
    - skill: code
      reads: [title, spec]
      writes: [summary]
      models: [large, small]   # first with a free slot
      thinking: high
      options: {agent: coder}
```

`options` are what the harness's manifest declares (Pi: `agent`), checked before any worker
runs. A project unsets one with `null` (`options: {agent: null}`).

### Rules of the configuration

- The central configuration is the whole configuration: a missing setting is an error, not a
  default (ADR 0012).
- Each key has one home: `config.yaml` or the state machine file (ADR 0015). A key in the
  wrong file, or written twice in one mapping, is refused.
- `platforms: {linux: {...}}` overrides settings on one platform, within the same file.
- A project cannot choose its own state machine, only override the central one.

### Upgrading an old configuration

Commands refuse an outdated `config.yaml` and say what it lacks. The usual fix is
`swarm init --force` (your file is kept as `config.yaml.bak`), then re-apply your
`model_servers`, `models`, `modules`, `profiles` and other changes. Specifically:

- **No `state_machine` key:** move `kinds`, `facts`, `commands` and `states` into
  `machine.yaml` and add `state_machine: "{config_dir}/machine.yaml"`.
- **No `web` key:** add `web: null`.
- **Project skills with `runs_on`:** remove it; set `working_copy` (`none` or `base`) and a
  `time_limit`.

## Modules

Every external dependency is a module behind a module type: Version Control (git), Harness
(Pi), Web Search (SearXNG), Code Hosting, Issue Tracking and Project Management (GitHub), and
Sandbox (bubblewrap). Version Control is always required; the others only when the state
machine uses them.

A module is a directory with a `module.yaml` manifest declaring its settings and per-run
options. Modules come only from the central `module_sources`; add yours after the default set:

```yaml
module_sources: ["package:swarm_defaults/modules", ~/swarm-modules]
```

A worker can always read its working copy, the run's scratch directory, and the Harness
module's own directory. Test a module with `swarm module-test path/to/module`.

## Configuration reference

Everything a configuration may say; a test keeps these tables in step with Swarm. A
project's `.swarm/config.yaml` may set every top-level key not marked central only.

### Top-level keys

| Key | What it holds |
| --- | --- |
| `projects_dir` | Where `swarm new` makes project folders. Central only. |
| `model_servers` | Each model server by name: `url`, `slots` (workers it runs at once) and an optional `api_key: {env: NAME}`. Central only. |
| `models` | Each model by name: its `id` on the server, the `servers` that serve it, its `context_window` and an optional default `thinking`. Central only. |
| `default_model` | The model a worker runs on when neither its step nor its skill's settings choose one, or null to let such a worker run on any declared model. |
| `skill_sources` | The directories skills are found in, in order; a later file replaces an earlier one of the same name. |
| `module_sources` | The directories modules are found in. Central only. |
| `profiles` | Each module's named profiles of settings: `{module: {profile: {setting: value}}}`. Central only. |
| `modules` | The module for each module type, as `{module: name, profile: name}`, or null for none. |
| `skills` | Per-skill settings: `model`, `thinking` and a `time_limit` in seconds that replaces the skill's. |
| `verification` | The command that proves a change works, or null. |
| `worker_environment` | Names of further environment variables workers and verification are given. |
| `limits` | `worker_retries`, `validation_retries`, `visit_limit`, `depth_limit`, `poll_interval` and `time_limit_grace` (seconds), and `verification_timeout` (seconds). Every one must be set. |
| `web` | `{host, port}` and an optional `token: {env: NAME}`: `swarm run` serves the web UI there, or null to leave it off. A host other than the loopback address needs a token. Central only. |
| `state_machine` | The file holding the state machine: a path that may start from `{config_dir}` or `~`, or is relative to the central configuration's directory. Central only. |
| `platforms` | Settings merged over the rest of the same file on one platform, by the name it starts: `linux`, `darwin`, `win32`. |

### State machine keys

These live only in the state machine file (ADR 0015).

| Key | What it holds |
| --- | --- |
| `kinds` | The values a `kind` fact may hold. |
| `facts` | Every fact, by name (see [Fact keys](#fact-keys)). A fact set to null is removed. |
| `commands` | The operator's commands on the machine (see [Command keys](#command-keys)). A command set to null is removed. |
| `states` | The states, by name (see [State keys](#state-keys)). A state set to null is removed. |
| `platforms` | The same as in the central file: what differs on one platform, merged over the rest of this file there. |

A source in `skill_sources` or `module_sources` may start from `{config_dir}` or `{project}`
(skills only), or be `package:<package>/<path>`.

### State keys

| Key | What it says |
| --- | --- |
| `steps` | The work, in order: a list of steps (see [Step keys](#step-keys)). A state without work is terminal. |
| `skill` | Shorthand for one step that runs this skill; the step's other keys are then written on the state. |
| `action` | Shorthand for one step that runs this action. |
| `with` | The shorthand action's settings. |
| `reads` | The shorthand skill's reads. |
| `writes` | The shorthand skill's writes. |
| `models` | The shorthand skill's models. |
| `thinking` | The shorthand skill's thinking level. |
| `options` | The shorthand skill's options for the harness. |
| `next` | The states the item may go to afterwards, in order; it enters the first whose requirements pass. `origin` names the state's recorded origin. |
| `requires` | The requirements an item must pass to enter the state. At least one. |
| `visit_limit` | How many times an item may enter this state, in place of `limits.visit_limit`. |
| `records_origin` | When true, an item entering the state records the state it came from as its origin, for `next: [origin]`. |
| `write_files` | Facts of type `files` whose files are written into a `branch` working copy before the state's worker starts. |
| `attention` | `{text: ..., shows: [fact, ...]}`: for a state where an item waits on something the operator does outside Swarm. An item resting there is marked as needing the operator, with `text` and the shown facts. Only a state with work may have it. |

### Step keys

| Key | What it says |
| --- | --- |
| `skill` | The skill a worker runs. A step names a skill or an action, not both. |
| `action` | The Swarm action to carry out (see [Actions](#actions)). |
| `with` | The action's settings. |
| `requires` | Requirements checked just before the step; if they fail, the step is skipped. |
| `reads` | What the worker is shown: item properties (`request`, `title`, `kind`, `impact`, `state`), facts, `completed:<state>`, and the same of `parent.`, `ancestors.`, `in_flight.` or the children a creating fact made (`research.findings`). |
| `writes` | The facts the worker returns; its result schema is built from them. At least one. |
| `models` | The configured models the worker may run on, most preferred first; one name may be written alone. |
| `thinking` | The thinking level its model runs with, over the model's own and the skill's setting. |
| `options` | Per-run options the configured harness's manifest declares, such as Pi's `agent`. Checked against the manifest, then by the harness, before any worker runs. |

`models`, `thinking`, `options`, `reads` and `writes` are for skills only; an action takes
only `with` and `requires`.

### Requirements

A requirement is a check's name, `{check: argument}`, a combinator, or `<module>.<check>`
for a check a module supplies.

| Check | Passes when |
| --- | --- |
| `has_kind` | The item has a kind. |
| `no_kind` | The item has no kind yet. |
| `kind_is` | Its kind is the one given, or one of a list. |
| `kind_not` | Its kind is not the one given, nor any of a list. |
| `has_origin` | It has recorded an origin. |
| `origin_is` | Its origin is the state given. |
| `top_level` | It has no parent. |
| `has_parent` | It has a parent. |
| `has_fact` | The fact (or a dotted path into it, `verification.passed`) is set and not empty; false counts as set. |
| `no_fact` | The fact has never been set, or was cleared. |
| `fact_true` | The fact is true. |
| `fact_false` | The fact is false. |
| `fact_empty` | The fact is unset or empty. |
| `fact_not_empty` | The fact is set and not empty. |
| `fact_is` | The fact holds the value given: `{fact_is: [fact, value]}`. |
| `facts_equal` | Two facts hold the same value: `{facts_equal: [a, b]}`. |
| `completed` | The item has completed the state given. |
| `visits_below` | The item has entered a state fewer than `count` times: `{visits_below: {state: s, count: n}}`. |
| `has_children` | It has children; with an argument, ones the fact given created. |
| `no_children` | It has no children; with an argument, none the fact given created. |
| `children_in` | Every child (`{via: fact, states: [...]}` for only those a fact created) is in one of the states. |
| `blockers_in` | Every blocker (`{via: fact, states: [...]}` for only those a fact made) is in one of the states. |
| `not` | The requirement given fails: `{not: requirement}`. |
| `any` | Every requirement of at least one group passes: `{any: [[...], [...]]}`. |

### Actions

| Action | `with:` | Needs | What it does |
| --- | --- | --- | --- |
| `wait` | nothing | none | Rests until one of the state's next states may be entered. |
| `set_facts` | `{fact: value, ...}` | none | Sets facts: `{fact: other}` copies another fact, null clears one. |
| `record_change` | `fact` | `version_control` | Records the item's branch against its integration branch: `{paths, diff}`. |
| `verify` | `fact` | `version_control` | Runs the project's verification on the item's branch: `{passed, exit_code, output}`. |
| `merge_branch` | `merged`, `conflicts` | `version_control` | Merges the item's branch into its integration branch; on a conflict records the paths instead. |
| `publish` | `pull_request` | none | Pushes the integration branch and opens a pull request, when Code Hosting is configured. |
| `await_merge` | `merged`, optional `pull_request` | none | Rests until the operator merges the integration branch into main, then sets `merged`. |
| `send_back` | `items`, `state`, optional `facts` | none | Sends the unfinished work of each item an `items` fact names to `state`, blocked by this item, setting `facts`. |
| `create_children` | `from`, `via`, optional `kind` | none | Creates a child per entry of a text list or pieces fact, through a children fact. |
| `note` | `text` | none | Adds the text to the item's history. |

An action's settings name facts in the facts table, except `set_facts`'s values, `send_back`'s
`state` and `facts`, `create_children`'s `kind`, and `note`'s `text`.

### Fact types

| Type | Holds |
| --- | --- |
| `text` | A string. |
| `text_list` | A list of strings. |
| `boolean` | True or false; the operator answers yes or no. |
| `integer` | A whole number. |
| `data` | Any JSON object, such as an action's record. |
| `files` | Files, each a path and its complete contents. |
| `items` | Numbers of other items of the same project, outside this item's own tree. |
| `option` | One entry of the list the fact named in `choices` holds. |
| `one_of` | One of the strings in `values`. |
| `pieces` | Each a title and a description, with the facts named in `carries`. |
| `kind` | The item's own kind, one of `kinds`. |
| `impact` | The item's own impact, 1 to 5. |
| `title` | The item's own title. |
| `findings` | Each a claim, its source and an exact quote; only those whose quote is found in the source are kept. |
| `questions` | Questions, each with options, a recommended option and trade-offs; each becomes a child item, as `creates` says. |
| `children` | Child items, each a title, a description and its blockers among earlier children, as `creates` says. |

### Fact keys

| Key | What it says |
| --- | --- |
| `type` | One of the fact types. |
| `description` | What workers are told the fact holds. |
| `choices` | `option` only: the fact holding the list to choose from. |
| `values` | `one_of` only: the strings it may hold. |
| `carries` | `pieces` only: the facts each piece carries to the child made from it. |
| `creates` | `questions` and `children` only: how their values become child items. |
| `mark` | Shown in `swarm status` while the fact is not empty. |

### `creates` keys

| Key | What it says |
| --- | --- |
| `state` | The state the child items enter. |
| `kind` | Their kind; otherwise the parent's. |
| `parts` | `questions` only: the fact each part of a question is recorded as (`options`, `recommended`, `tradeoffs`). |
| `files_first` | `children` only: a first child that carries a `files` fact's files and blocks the others, as `{fact, title, state, facts}`. |
| `depth_limited` | `children` only: whether creating them counts toward `limits.depth_limit` (default true). |

### Command keys

| Key | What it says |
| --- | --- |
| `help` | The command's help text. |
| `create` | Creates an item from the command's text: `{state, kind}`. |
| `set` | Sets a fact on an item waiting in one of `states`, and wakes it: `{fact, states, choices, shows}`. |
| `move` | Moves an item to a state, setting `facts`, and with `descendants: true` its unfinished descendants too. |

A command does exactly one of `create`, `set` and `move`.

### Skill front matter

| Key | What it says |
| --- | --- |
| `description` | What the skill is for. |
| `tools` | Abstract tools (`read_files`, `edit_files`, `run_commands`, `search_web`) or tools a module supplies. |
| `time_limit` | Seconds the worker may run. Required. |
| `working_copy` | `none`; `base`, a copy of the item's integration branch (or of main before it exists); `item`, a copy of the item's own branch to read; or `branch`, the item's own branch to change. Required. |

### Module types

| Module type | Required when |
| --- | --- |
| `version_control` | Always. |
| `harness` | Any step runs a skill. |
| `web_search` | Any skill uses `search_web`. |
| `code_hosting` | Optional: used by `publish` and `await_merge` when configured. |
| `issue_tracking` | Optional. |
| `project_management` | Optional. |
| `sandbox` | Optional: confines harness workers wherever one is configured. |

An action's `needs` add to these.

### Module manifest keys

A module is a directory with a `module.yaml`:

| Key | What it says |
| --- | --- |
| `name` | The module's name: lower-case letters, digits, `-` and `_`. |
| `version` | Its version. |
| `description` | What it is. |
| `provides` | The module types it provides, each with the contract version it speaks. |
| `entry` | `file.py:factory`, the function that makes it from its settings. |
| `requires` | Python packages it needs installed. |
| `settings` | The settings a profile may give it, by name. |
| `options` | The per-run options a step may give its worker, by name. An option cannot be a secret. |
| `checks` | Requirement checks it supplies, named `<module>.<check>` in configuration. |
| `tools` | Tools it supplies to workers, each with a name, description and JSON Schema parameters. |
| `tests` | The directory of its own tests (default `tests`). |

### Setting and option keys

| Key | What it says |
| --- | --- |
| `type` | One of the setting types. |
| `default` | Its value when a profile leaves it out. Settings only: an option is given as written. |
| `required` | Whether a profile must give it. |
| `description` | What it does. |

### Setting and option types

| Type | Holds |
| --- | --- |
| `string` | A string. |
| `integer` | A whole number. |
| `number` | A number. |
| `boolean` | True or false. |
| `list` | A list. |
| `mapping` | A mapping. |
| `path` | A file or directory path, which may start from `{config_dir}` or `~`, resolved before the module sees it. Settings only. |
| `secret` | Where a secret comes from, `{env: NAME}` or `{login: NAME}`, never the value. Settings only. |

## Develop

```sh
uv run pytest     # needs no model server and no network
uv run pyright
```
