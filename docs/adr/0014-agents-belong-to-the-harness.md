# Agents belong to the harness, and a step chooses one through the options the harness declares

An agent is an execution persona: a Markdown file whose YAML front matter configures it, with the persona's instructions as its body. A harness worker runs as one agent and may dispatch others as subagents. Skills stay harness-neutral (the job, its abstract tools, its time limit and working copy), but agent files are written for a particular harness. We decided that agents are part of a harness module's configuration, not of the state machine or of core. A harness's agents live in the operator's central configuration directory under `modules/<module>/agents/`, named by a setting of the module's profile. A project cannot add agents or override them (ADR 0007). Core has no concept of an agent. A module's manifest may declare typed per-run `options:`, as it declares its `settings:`. A step gives `options: {agent: reviewer}`. Core validates the options against the configured harness's manifest when it loads the configuration, and passes them to the module as one generic mapping. The harness checks at load that each named agent exists.

## Considered Options

- **An `agent` field in the harness contract**: rejected because it would make one harness's concept part of every harness's contract.
- **A step chooses a profile of the harness, one profile per persona**: rejected because profiles hold settings and credentials, and they would multiply.
- **Options passed through unread and checked only when the worker runs**: kept only as the fallback, because a misnamed agent would surface hours into a run instead of at startup.
- **Agents beside skills in the state machine's own sources**: rejected because agent files are harness-specific, and only skills are meant to survive a change of harness.

## Consequences

Core still chooses the model. It rations model-server slots, so it must know which model a worker uses before starting it. A step may list the configured models it can run on, in order of preference, and core starts the worker on the first one with a free slot. An agent file never names a model. A skill's tools are the ceiling for the whole session: an agent may only narrow them, in the harness's own tool names. A persona lists the subagents it may dispatch, one level deep. Subagents run one at a time inside the worker's slot and time limit, and only the worker's own report is validated. Naming an agent is optional; without one the harness runs its default persona. A machine that names agents needs a harness that supplies agents of those names.
