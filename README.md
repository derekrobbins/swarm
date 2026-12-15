# Swarm

Swarm manages multiple agentic workers through a software development workflow in which
requests are expanded, then decomposed until each piece of work is small, well scoped and
well defined. It is built for local models on your own hardware: every worker does one
narrow job, every result is validated against a schema, every research finding is checked
against its source, and nothing reaches your main branch without you.

The vocabulary is defined in [GLOSSARY.md](GLOSSARY.md); the decisions that are hard to
reverse are in [docs/adr/](docs/adr/).

## Prerequisites

Swarm itself needs Python 3.13 or newer and [uv](https://docs.astral.sh/uv/). The default
configuration also needs the software its modules drive, installed on the machine that runs
`swarm run`:

- **git**, for Version Control.
- **Pi**, for harness workers, which in turn needs **Node.js 22.19 or newer**. Install Node
  first, then Pi as [its own instructions](https://github.com/earendil-works/pi) say, for
  example `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`. Check with
  `node --version` and `pi --version`.
- **A model server** that speaks the OpenAI API and supports native tool calling, which Pi
  relies on.
- **SearXNG**, for web search, with JSON output enabled (`search: {formats: [html, json]}`
  in its settings; it is off by default).
- **bubblewrap** (`bwrap`), on Linux only, to confine harness workers.
- For the optional GitHub module, a token from an environment variable or the `gh` login.

On Linux the sandbox hides your home directory from harness workers, and Node and Pi are
usually installed under it. See [Programs under your home directory](#programs-under-your-home-directory)
before the first run.

Any of these can be swapped for another module of the same module type; see
[Modules](#modules).

## Install

Swarm comes as two distributions: `swarm`, the engine, and `swarm-defaults`, the default set,
which holds the included configuration and the modules it names and ships the `swarm`
command. From the top of this checkout, install the default set; it brings the engine with it:

```sh
./install.sh
```

Run it again after each pull. It runs `uv tool install --reinstall ./defaults`: uv copies the
code into its own environment, and the version number does not change between commits, so
a plain `uv tool install` after a pull keeps the old code. A `swarm run` that is already
running keeps the code it started with, and the script names any it finds so you can
restart them.

The first command to run is `swarm init`. It copies the included configuration into the
central configuration directory and opens it in your editor (`$VISUAL`, else `$EDITOR`, else
the platform's way of opening a file); every other command but `swarm module-test` refuses
to run until it exists. It copies `config.yaml`, the state machine it names in
`machine.yaml`, the skills in `skills/` and the harness's agents in `modules/pi/agents/`. Modules are not copied: the configuration names them as
`package:swarm_defaults/modules`, and upgrading `swarm-defaults` upgrades them in place.

The copy is yours, and nothing upstream changes it. Its first line records which version of
`swarm-defaults` it came from; `swarm init --diff` shows, file by file, what the installed
version would change in it, without changing anything. `swarm init --force` copies the
included files again over the ones already there and leaves any file of your own, such as
an extra skill or agent, alone. Each file it replaces whose content differs from the new
copy, such as a `config.yaml` or `machine.yaml` you edited or one the new version changes,
it first keeps beside the copy as `<name>.bak`, over any older `.bak` of that file: move a
`.bak` you want to keep before running it again.
When `config.yaml` already exists, `swarm init` only opens it.

## Configure

Swarm reads one central file: `config.yaml` in the platform's configuration directory
(`~/.config/swarm/` on Linux, `~/Library/Application Support/swarm/` on macOS), or
`$SWARM_HOME/config/config.yaml` when `SWARM_HOME` is set, and the state machine file it
names with `state_machine` (`machine.yaml` beside it). `swarm init` writes both; what you
will want to change first is how to reach your model servers and which modules to use:

```yaml
projects_dir: ~/projects

model_servers:
  desk:   {url: http://desk.local:8080/v1, slots: 1}
  laptop: {url: http://localhost:8080/v1, slots: 1, api_key: {env: LAPTOP_KEY}}

models:
  qwen: {id: qwen4-35b-a3b, servers: [desk, laptop], context_window: 32768}
default_model: qwen

modules:
  web_search: {module: searxng}
  code_hosting: {module: github, profile: personal}   # optional

profiles:
  searxng: {default: {url: http://localhost:8888}}
  github:  {personal: {owner: me, token: {login: gh}}}
```

Each model server runs as many workers at once as its `slots`, so adding a server or a slot
adds capacity. A step may list the models it can run on, in order of preference
(`models: [qwen, small]`), and its worker starts on the first with a free slot. Secrets are
named by where they come from, never written in the file: a model server's key with
`{env: NAME}`, a module's secret with `{env: NAME}` or, where the module supports it, a
login such as `{login: gh}`.

Workers and the verification command never see your credentials: they start with only
`PATH`, `HOME`, the locale and the temporary directory from your environment. Name any other
variables they need with `worker_environment: [NODE_OPTIONS]`. On Linux, the default
configuration runs harness workers inside bubblewrap; if a Sandbox is configured but missing,
`swarm run` refuses to start.

Each project has `.swarm/config.yaml`, which overrides the central file key by key, and may
have `.swarm/machine.yaml`, which changes the state machine for that project state by state.
At the least, set the command that proves a change works:

```yaml
verification: uv run pytest
```

## Use

```sh
swarm new myapp                        # create and register a project
swarm propose myapp "add a dark mode"  # propose work in plain language
swarm research myapp "which charting library suits us?"
swarm run                              # start the orchestrator (foreground)
swarm status                           # items, claims, stalls and what waits for you
swarm answer myapp#12 --option 2       # answer question item 12 of myapp, or: --text "my own answer"
swarm history myapp#7                  # why an item went where it did
swarm retry myapp#7 | swarm reject myapp#7 | swarm impact myapp#7 5
swarm remove myapp                     # unregister a project; add --delete-folder to delete its folder too
```

`swarm status` marks an item that waits on something you do outside Swarm, such as merging a branch, with `! needs you`.

Each project numbers its own items from 1, and you name an item by its project and its
item number, as `myapp#7`. Inside a project's folder the number alone will do:
`swarm history 7`.

`swarm remove` deletes the project's items, their history, working copies and worker run
files, after you type the project's name (or pass `--yes`). It keeps the project's folder
unless you pass `--delete-folder`, and it leaves a repository published to code hosting and
any mirrored issues as they are. It refuses while a worker is on one of the project's items.

`swarm run` prints what Swarm does as it happens: each worker run starting and ending, each
move of an item from one state to another, each stall with its reason, and what you do from
another terminal (`retry`, `answer`, `impact`). `swarm history <item>` shows the same for one
item afterwards, with each worker's full log.

```text
14:02:07  myapp #1  classify started on desk with qwen (pi, attempt 1)
14:02:09  myapp #1  classify ok after 2.1s
14:02:09  myapp #1  classify -> expand (after classify)
14:02:31  myapp #1  expand -> researching (after expand)
14:02:51  myapp #2  research-web failed after 18s: Pi exited with code 1: ...
14:03:40  myapp #2  stalled: research-web failed 3 times; last error: Pi exited with code 1: ...
14:05:12  myapp #2  retry: cleared by the operator
```

When a top-level item is finished, Swarm opens one pull request for its integration branch
(or, without Code Hosting, leaves the branch `swarm/<item number>` for you to merge). Once you
merge it, Swarm marks the item done.

### The web UI

Swarm can also show you what it is doing in a browser. It is off until the central
`config.yaml` has a `web` key: `web: null` leaves it off, and `web: {host: 127.0.0.1, port: 8377}`
makes `swarm run` serve it, print `Web UI: http://127.0.0.1:8377/` before it says it is running,
and stop serving it when `swarm run` stops.

```yaml
web: {host: 127.0.0.1, port: 8377}                                       # this computer only
web: {host: 0.0.0.0, port: 8377, token: {env: SWARM_WEB_TOKEN}}          # reachable from elsewhere
```

- **Home** puts what needs attention first, each item with the question or the fact you are
  to act on and the buttons to answer it, then every project with how many of its items are
  under way, resting and finished, and the activity feed `swarm run` prints.
- **A project** is a tree of its items under their parents, with the finished ones folded
  away, or, with `?view=board`, a board with a column for each state.
- **An item** shows its request, facts, findings, children, blockers and its history, with
  each worker run's inputs, result and log.
- Every command the command line has is there too: create items, answer, move, retry, set an
  impact, create and remove projects. Answering takes your own words, with line breaks.

The pages update within a couple of seconds of anything being recorded, including what you
do from another terminal, and the tab's title shows how many things need your attention. A page
with an answer you have started typing and not sent waits until you send or clear it, and then
updates.

Anyone who reaches the web UI acts as you. A host that is not the loopback address needs a
token, `token: {env: NAME}`, which names the environment variable it comes from (never the
token itself) and which you type on a sign-in page, once per start of `swarm run` and per
browser session. Make it long and random, such as the output of
`python -c "import secrets; print(secrets.token_urlsafe(32))"`.

The UI answers only requests that name it as you reached it. A loopback or named host is
reached at exactly its own host and port, such as `http://127.0.0.1:8377/`. Swarm serves plain
HTTP, so on a network that is not yours put it behind something that adds TLS: bind a wildcard
host (`0.0.0.0` or `::`) with a token, and put a proxy in front that passes the `Host` header
through.

## The workflow is configuration

`swarm init` copies the default state machine, from
[defaults/src/swarm_defaults/config/machine.yaml](defaults/src/swarm_defaults/config/machine.yaml)
in the default set, into your central configuration directory beside the
[configuration](defaults/src/swarm_defaults/config/config.yaml) that names it, and your copy
is what runs (ADR 0015). Nothing in Swarm's code knows its states, skills, facts, commands,
agents or modules. The two included files are written as a worked example: each construct
is explained where it is first used, in the file that holds it, and the [Configuration reference](#configuration-reference)
lists them all.

- **States** list their work: skills, each with the facts its worker `reads` and `writes`,
  or Swarm's own generic actions, such as `wait`, `verify` and `merge_branch`. They also
  list the states they may lead to, and their requirements, written from a fixed set of
  named checks.
- **Facts** are defined once, with their type and description, in the `facts:` table; a
  worker's result schema is built from the facts its step writes.
- **Questions are items.** Resolution (judge, blind answer, match, agree or ask you) is
  ordinary states over them.
- **Research is items too.** Expansion describes an item only from the request, findings
  and settled answers, and makes a research request for anything else, even what a model
  thinks it knows. Each request becomes a research item that one worker carries out from
  the codebase or from the web. The item is expanded again after each round, for up to 5
  rounds; research still outstanding after that is recorded on it and marked
  `research limited` in `swarm status` (ADR 0011).
- **Commands** such as `propose`, `research`, `answer`, `rework` and `reject` are
  configuration too: each creates an item, sets a fact on an item waiting for you, or
  moves an item.
- **Constraints and preferences** are checked against the main branch's code and against
  in-flight work. If written code conflicts, you choose with `swarm rework <item> yes|no`
  whether it is reworked. In-flight work that would not follow the constraint waits for
  it to be merged, then is refined again (ADR 0010).

Override one state in a project, or replace the whole machine.

### Skills

A skill is a Markdown file holding the instructions for one kind of job and how its worker
runs: the tools it needs (`read_files`, `edit_files`, `run_commands`, `search_web`, or a
tool a module supplies, named without reference to any harness), its time limit and its
working copy. A skill never chooses its model. Skills are found in the directories
`skill_sources` lists, and nowhere else. In the included configuration those are the
central `skills/` directory, then a project's `.swarm/skills/`; a later file of the same
name replaces an earlier one:

```yaml
skill_sources:
  - "{config_dir}/skills"
  - "{project}/.swarm/skills"
```

`{config_dir}` is the directory holding the central configuration, `{project}` the
project's folder, and `package:<package>/<path>` a directory inside an installed package.

### The harness and its agents

Every worker runs through the Harness, Pi in the included configuration (ADR 0013). A
harness may run a worker as an agent: an execution persona the worker takes on, which may
dispatch other agents as subagents within its own session (ADR 0014). Agents belong to the
harness, not to the state machine, so they are written for it. Pi's agents are the
Markdown files in `modules/pi/agents/` beside your configuration, which `swarm init` copies
there and the pi profile's `agents` setting names. The included set has five:

| Agent | Runs the skills of | Pi tools it keeps | Dispatches |
| --- | --- | --- | --- |
| coder | `code` | all the skill gives | scout |
| reviewer | `review`, `grill` | read, grep, find, ls | scout |
| architect | `grill-arch`, `spec`, `decompose` | read, grep, find, ls | scout |
| researcher | `research-code`, `research-web` | all the skill gives | none |
| scout | none: it is only a subagent | read, grep, find, ls | none |

An agent file's YAML front matter gives a `description`, optionally the Pi `tools` it keeps
and the `agents` it may dispatch; its body is the persona. Its tools can only narrow its
skill's tools, never widen them. Subagents are one level deep, run one at a time inside
the worker's slot and time limit, and only the worker reports. An agent never names a
model. Add your own agent files beside the included ones; a project cannot add or override
agents.

### How a step runs its worker

A step that runs a skill may choose how its worker runs:

```yaml
code:
  steps:
    - skill: code
      reads: [title, spec]
      writes: [summary]
      models: [large, small]   # in order of preference
      thinking: high
      options: {agent: coder}
```

`models` names configured models in order of preference, and the worker starts on the
first whose model servers have a free slot; when all are busy it waits for the first slot
freed on any of them. Without `models`, the skill's entry under `skills:` chooses, then
`default_model`, and without those the worker runs on any declared model, in the order the
models are declared. Swarm refuses to start while a state runs a skill and no model is
declared. `thinking` sets the model's thinking level over its own. `options` are
what the configured harness's manifest declares a step may choose: Pi's is `agent`, and
without one the worker has only the skill's instructions. Swarm checks the options against
the manifest, and the harness checks them (Pi: that each named agent and its subagents
exist and are well formed) when a project is checked, before any worker runs. Options are
given to the harness as written. A project's `.swarm/machine.yaml` unsets an option the
central state machine gives a state with `null` (`options: {agent: null}`), or all of them
with `options: null`.

### The copy is the whole configuration

The central configuration is the whole configuration: nothing lies under it, and a setting
it leaves out is an error (ADR 0012). It is two files: `config.yaml`, and the state machine
it names with `state_machine` (ADR 0015). Each key belongs to exactly one of them, and one
that is in the wrong file is refused, as is a key written twice in one mapping of any
configuration file, which YAML would otherwise settle by keeping the last. Until it exists, every command except `swarm init`
and `swarm module-test` refuses to run. A configuration file may also say what differs on
one platform, under `platforms: {linux: {...}}`; within one file a platform's block wins
over the same file's top-level settings, so change a setting it sets there. A project's
`.swarm/config.yaml` still merges over the whole central file, and its `.swarm/machine.yaml`
over the whole central state machine. A project cannot choose a state machine of its own,
and its `.swarm/config.yaml` may not hold the state machine's keys.

### Upgrading from an earlier swarm

An earlier swarm kept its own settings under the central file, so a central file written for
it lacks most of what is now required, and every command but `swarm init` and
`swarm module-test` refuses it, naming
what it lacks. Move the file aside, run `swarm init` to copy the included configuration, then
re-apply your own settings to the new copy: `model_servers`, `models`, `default_model`, your
`modules` and `profiles`, and anything else you had changed. (`swarm init --force` does the
first two steps at once, keeping the old file as `config.yaml.bak`.) A project's own skills
lose `runs_on`, since every worker now runs through the harness: give a former model skill
`working_copy: none` and any other `working_copy: base`, and give each a `time_limit`, which
used to default to 600 seconds and must now be set.

### Moving the state machine out of config.yaml

A central `config.yaml` written before the state machine had its own file still holds
`kinds`, `facts`, `commands` and `states`, and every command but `swarm init` and
`swarm module-test` refuses it with how to move them. Cut those four keys, with their
comments and any under its `platforms:` blocks, into `machine.yaml` beside `config.yaml`, and add `state_machine: "{config_dir}/machine.yaml"` to `config.yaml`. (Or run
`swarm init --force` to copy the included pair, then re-apply your changes.)

### Adding `web` to an existing central configuration

`web` is a required central key (ADR 0016), so a central `config.yaml` written before the web UI
is refused until it has one. Add `web: null` to leave the web UI off, or
`web: {host: 127.0.0.1, port: 8377}` to have `swarm run` serve it.

## Modules

Every external dependency is a module behind a module type: Version Control (git), Harness
(Pi), Web Search (SearXNG), Code Hosting, Issue Tracking and Project Management (GitHub) and
Sandbox (bubblewrap, Linux). Only Version Control is always required; the rest are required
when the state machine uses them: a Harness when any step runs a skill, Web Search when a
skill uses `search_web`, and whatever a step's action needs. A project is refused at startup,
naming what needs a missing module type.

A module is a directory with a `module.yaml` manifest, which declares the settings a profile
may give it and the per-run `options` a step may give its workers (see
[Module manifest keys](#module-manifest-keys)); the default ones in
[defaults/src/swarm_defaults/modules/](defaults/src/swarm_defaults/modules/) are written the
same way as yours. Modules are found only in the directories `module_sources` lists in the central
configuration, so add yours after the default set:

```yaml
module_sources: ["package:swarm_defaults/modules", ~/swarm-modules]
```

A harness worker's process can count on reading three places, whatever the Sandbox hides: its
working copy, the run's scratch directory, and the Harness module's own directory (read-only).
A module that points its worker at a file keeps it in one of them.

Check a module with `swarm module-test`, which needs no configuration:

```sh
swarm module-test path/to/module   # its own tests plus the contract suite for each type it provides
```

## Programs under your home directory

On Linux, harness workers run inside bubblewrap with your home directory replaced by an empty
one, so a worker cannot read your files or credentials. Programs installed under your home
disappear with it, and Node (through nvm) and Pi (through its installer) usually are. Two
things must then be true for a worker to start.

Swarm's own files need nothing from you: it has the sandbox show the Harness module's
directory read-only, wherever Swarm is installed, so a worker can load what the module
ships (Pi's extension, for one).

**The sandbox shows the directories the programs live in.** Find where they really are:

```sh
readlink -f "$(which pi)" "$(which node)"
# /home/you/.pi/agent/bin/pi
# /home/you/.nvm/versions/node/v26.15.0/bin/node
```

and name each directory under your home in the central configuration. Workers see them
read-only:

```yaml
profiles:
  bubblewrap:
    default:
      expose: [~/.pi, ~/.nvm]
```

**`swarm run` is started with those programs on its `PATH`.** Workers get the `PATH` of the
process that runs `swarm run`, not the one in your shell's startup files. nvm only adds
Node to the `PATH` of interactive shells, so a service, a cron job, or a shell opened before
Node was installed does not have it. Check in the shell that starts Swarm, or set `PATH` in
the service's definition:

```sh
which pi node && swarm run
```

To see what a worker will see without running one, start a shell confined the same way,
from the shell that starts Swarm. It should print both paths and Pi's version:

```sh
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs "$HOME" \
      --ro-bind ~/.pi ~/.pi --ro-bind ~/.nvm ~/.nvm \
      -- sh -c 'command -v pi node && pi --version'
```

What each failure looks like in `swarm status`:

| The stall says | What is wrong |
| --- | --- |
| `bwrap: execvp pi: No such file or directory` | Pi is not installed, not on the `PATH` of `swarm run`, or under a home directory that is not exposed. |
| `/usr/bin/env: 'node': No such file or directory` | Pi started but cannot find Node: Node is not on the `PATH` of `swarm run`, or its directory is not exposed. |

After fixing either, restart `swarm run` and clear the stall with `swarm retry <item>`.

## Configuration reference

Everything a configuration may say. The central file may set every top-level key; a
project's `.swarm/config.yaml` may set all but those marked central only. The state machine
keys go in the state machine's file, and a project's in its `.swarm/machine.yaml`. A test checks these
tables against what Swarm accepts.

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

The state machine is a file of its own, which the central configuration names with
`state_machine` (ADR 0015). It holds these keys and no others, and the central file holds
none of them.

| Key | What it holds |
| --- | --- |
| `kinds` | The values a `kind` fact may hold. |
| `facts` | Every fact, by name (see [Fact keys](#fact-keys)). A fact set to null is removed. |
| `commands` | The operator's commands on the machine (see [Command keys](#command-keys)). A command set to null is removed. |
| `states` | The states, by name (see [State keys](#state-keys)). A state set to null is removed. |
| `platforms` | The same as in the central file: what differs on one platform, merged over the rest of this file there. |

A source in `skill_sources` or `module_sources` may start from `{config_dir}` (the central
configuration's directory) or `{project}` (a project's folder; skills only), or be
`package:<package>/<path>`, a directory inside an installed package.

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
