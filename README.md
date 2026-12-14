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
command. Install the default set; it brings the engine with it:

```sh
uv tool install ./defaults
```

The first command to run is `swarm init`. It copies the included configuration into the
central configuration directory and opens it in your editor (`$VISUAL`, else `$EDITOR`, else
the platform's way of opening a file); every other command refuses to run until it exists.
It copies `config.yaml`, the skills in `skills/` and the harness's agents in
`modules/pi/agents/`. Modules are not copied: the configuration names them as
`package:swarm_defaults/modules`, and upgrading `swarm-defaults` upgrades them in place.

The copy is yours, and nothing upstream changes it. Its first line records which version of
`swarm-defaults` it came from; `swarm init --diff` shows, file by file, what the installed
version would change in it, without changing anything. `swarm init --force` copies the
included files again over the ones already there and leaves any file of your own, such as
an extra skill or agent, alone. When `config.yaml` already exists, `swarm init` only opens it.

## Configure

Swarm reads one central file: `config.yaml` in the platform's configuration directory
(`~/.config/swarm/` on Linux, `~/Library/Application Support/swarm/` on macOS), or
`$SWARM_HOME/config/config.yaml` when `SWARM_HOME` is set. `swarm init` writes it; what you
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

Each project has `.swarm/config.yaml`, which overrides the central file key by key. At the
least, set the command that proves a change works:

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
14:02:07  myapp #1  classify started on desk with qwen (model, attempt 1)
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

## The workflow is configuration

The default state machine lives in
[defaults/src/swarm_defaults/config/config.yaml](defaults/src/swarm_defaults/config/config.yaml),
in the default set, not in Swarm's code, and your copy of it is what runs. Nothing in Swarm's code knows its states, skills, facts,
commands or modules:

- **States** list their work: skills, each with the facts its worker `reads` and `writes`,
  or Swarm's own generic actions (`wait`, `set_facts`, `record_change`, `verify`,
  `merge_branch`, `publish`, `await_merge`, `send_back`, `create_children`, `note`). They also list the states they may lead to,
  and their requirements, written from a fixed set of named checks.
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

Skills are Markdown files holding the instructions for a job and how its worker runs
(a harness session or one model call, model, tools, time limit, working copy). They are
found in the directories `skill_sources` lists, and nowhere else. In the included
configuration those are the central `skills/` directory, then a project's `.swarm/skills/`;
a later file of the same name replaces an earlier one:

```yaml
skill_sources:
  - "{config_dir}/skills"
  - "{project}/.swarm/skills"
```

`{config_dir}` is the directory holding the central configuration, `{project}` the
project's folder, and `package:<package>/<path>` a directory inside an installed package. A
configuration file may also say what differs on one platform, under
`platforms: {linux: {...}}`.

The central configuration is the whole configuration: nothing lies under it, and a setting
it leaves out is an error (ADR 0012). Swarm refuses to run until it exists.

## Modules

Every external dependency is a module behind a module type: Version Control (git), Harness
(Pi), Web Search (SearXNG), Code Hosting, Issue Tracking and Project Management (GitHub) and
Sandbox (bubblewrap, Linux). Only Version Control is always required; the rest are required
when the state machine uses them: a Harness when any step runs a skill, Web Search when a
skill uses `search_web`, and whatever a step's action needs. A project is refused at startup,
naming what needs a missing module type.
A module is a directory with a `module.yaml` manifest; the default ones in
[defaults/src/swarm_defaults/modules/](defaults/src/swarm_defaults/modules/) are written the same way as
yours. Modules are found only in the directories `module_sources` lists in the central
configuration, so add yours after the default set:

```yaml
module_sources: ["package:swarm_defaults/modules", ~/swarm-modules]
```

a harness worker's process can count on reading three places, whatever the Sandbox hides: its
working copy, the run's scratch directory, and the Harness module's own directory (read-only).
A module that points its worker at a file keeps it in one of them.

Check a module with:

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

## Develop

```sh
uv run pytest     # needs no model server and no network
uv run pyright
```
