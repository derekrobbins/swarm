# The state machine is its own file, named by the central configuration

The central `config.yaml` held both the environment Swarm runs in (model servers, models, profiles, modules, sources, limits) and the state machine (kinds, facts, commands, states). The two change for different reasons, and the environment settings got lost above several hundred lines of states. We decided that the state machine lives in its own file. The central `config.yaml` names that file with a required `state_machine` key, such as `state_machine: "{config_dir}/machine.yaml"`. Each key has exactly one home. A machine file may hold only `kinds`, `facts`, `commands`, `states` and `platforms`, and `config.yaml` may hold none of those four. A project changes the machine in its own `.swarm/machine.yaml`, which merges over the central machine state by state, as `.swarm/config.yaml` merges over `config.yaml`. The central configuration is the pair: `swarm init` copies both, and its version header stays on `config.yaml`.

## Considered Options

- **A fixed `machine.yaml` beside `config.yaml`**: rejected because core would hold a filename of its own (ADR 0009). With a key, swapping one machine for another is an ordinary one-line change.
- **Letting `state_machine` name an installed package's file (`package:<pkg>/<path>`)**: rejected for the reason ADR 0012 gives. A machine that upgraded in place could silently stop fitting the skills that were copied alongside it, and the included machine would become a layer again. Only file paths are accepted.
- **Letting a project choose its own machine**: rejected because a project's repository would then decide which actions Swarm performs on the operator's machine (ADR 0007). `state_machine` is central only, and a project changes the machine only through `.swarm/machine.yaml`.
- **Still reading machine keys from `config.yaml`, as a fallback or merged over the file**: rejected because a state would then have two places to be defined.

## Consequences

An existing single-file `config.yaml` is refused until its four machine keys move into their own file and `state_machine` names it. The error message is the whole migration path: there is no command that splits the file. The worked example ADR 0012 asks for now spans both files, and each explains the constructs it holds.
