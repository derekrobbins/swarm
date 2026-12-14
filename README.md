# Swarm

Swarm manages multiple agentic workers through a software development workflow in which
requests are expanded, then decomposed until each piece of work is small, well scoped and
well defined. It is built for local models on your own hardware: every worker does one
narrow job, every result is validated against a schema, every research finding is checked
against its source, and nothing reaches your main branch without you.

The vocabulary is defined in [GLOSSARY.md](GLOSSARY.md); the decisions that are hard to
reverse are in [docs/adr/](docs/adr/).

## Install

```sh
uv tool install .
```

## Configure

Swarm reads one central file: `config.yaml` in the platform's configuration directory
(`~/.config/swarm/` on Linux, `~/Library/Application Support/swarm/` on macOS), or
`$SWARM_HOME/config/config.yaml` when `SWARM_HOME` is set. It holds only how to reach
your model servers and which modules to use:

```yaml
projects_dir: ~/projects

model_servers:
  desk:   {url: http://desk.local:8080/v1}
  laptop: {url: http://localhost:8080/v1, api_key: {env: LAPTOP_KEY}}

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

Each model server runs one worker at a time, so adding a server adds capacity. Secrets are
named by where they come from, never written in the file: a model server's key with
`{env: NAME}`, a module's secret with `{env: NAME}` or, where the module supports it, a
login such as `{login: gh}`.

Workers and the verification command never see your credentials: they start with only
`PATH`, `HOME`, the locale and the temporary directory from your environment. Name any other
variables they need with `worker_environment: [NODE_OPTIONS]`. On Linux, agent workers run
inside bubblewrap; if it is configured but missing, `swarm run` refuses to start.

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
swarm answer 12 --option 2             # answer question item 12, or: --text "my own answer"
swarm history 7                        # why an item went where it did
swarm retry 7 | swarm reject 7 | swarm impact 7 5
```

When a top-level item is finished, Swarm opens one pull request for its integration branch
(or, without Code Hosting, leaves the branch `swarm/<item>` for you to merge). Once you
merge it, Swarm marks the item done.

## The workflow is configuration

The default state machine lives in [src/swarm/default_config.yaml](src/swarm/default_config.yaml).
Nothing in Swarm's code knows its states, skills, facts or commands:

- **States** list their work: skills, each with the facts its worker `reads` and `writes`,
  or Swarm's own generic actions (`wait`, `set_facts`, `record_change`, `verify`,
  `merge_branch`, `publish`, `await_merge`). They also list the states they may lead to,
  and their requirements, written from a fixed set of named checks.
- **Facts** are defined once, with their type and description, in the `facts:` table; a
  worker's result schema is built from the facts its step writes.
- **Questions are items.** Resolution (judge, blind answer, match, agree or ask you) is
  ordinary states over them.
- **Commands** such as `propose`, `research`, `answer`, `rework` and `reject` are
  configuration too: each creates an item, sets a fact on an item waiting for you, or
  moves an item.
- **Constraints and preferences** are checked against the main branch's code and against
  in-flight work. If written code conflicts, you choose with `swarm rework <id> yes|no`
  whether it is reworked. In-flight work that would not follow the constraint waits for
  it to be merged, then is refined again (ADR 0010).

Override one state in a project, or replace the whole machine.

Skills are Markdown files holding the instructions for a job and how its worker runs
(an agent session or one model call, model, tools, time limit, working copy). The
built-in set is in [src/swarm/skills/](src/swarm/skills/); a file of the same name in the
central `skills/` directory or a project's `.swarm/skills/` replaces it.

## Modules

Every external dependency is a module behind a module type: Version Control (git), Agent
(Pi), Model (any OpenAI-compatible server), Web Search (SearXNG), and optionally Code
Hosting, Issue Tracking and Project Management (GitHub) and Sandbox (bubblewrap, Linux).
A module is a directory with a `module.yaml` manifest; the built-in ones in
[src/swarm/modules/builtin/](src/swarm/modules/builtin/) are written the same way as yours.
Add your own with `module_sources` in the central configuration, and check it with:

```sh
swarm module-test path/to/module   # its own tests plus the contract suite for each type it provides
```

## Develop

```sh
uv run pytest     # needs no model server and no network
uv run pyright
```
