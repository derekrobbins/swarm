# Modules, credentials and project configuration sit outside the workers' reach

A module is Python loaded into Swarm's own process, so it runs with the operator's full privileges, outside any sandbox. Workers are model-driven, edit files in a repository, and on local models cannot be assumed to behave. Project configuration lives in that same repository under `.swarm/`. We decided on a boundary that keeps everything privileged on the operator's side of it:

- Only the central configuration can add a module source. A project can only choose among the modules already added there.
- Module settings live in the central configuration as named profiles, and a project picks a profile by name. No module setting or credential lives in a repository.
- The central configuration names where a secret comes from (an environment variable or an existing login) and never contains the value.
- Workers never hold credentials. Every authenticated action, such as pushing, opening a pull request or mirroring an issue, is done by a module inside the orchestrator; a worker only edits files in its working copy.
- Swarm reads `.swarm/` from the project folder itself, never from a worker's working copy. The sandbox makes `.swarm/` read-only to workers, and Swarm rejects any change that touches it. Only the operator edits it.

## Considered Options

- **Let project configuration add modules or override module settings**: rejected because a worker that edits `.swarm/` could point Swarm at arbitrary code or read credentials.
- **Read project configuration only from the main branch**: rejected because the operator could not try a configuration change without first merging it.
- **Run each module as a separate, isolated program**: not chosen for now because it is far more to build. Every module call takes and returns plain data only, so a module could later be hosted outside Swarm's process without changing.

## Consequences

An item can never change project configuration or project skills; the operator does that by hand. An agent worker's process still needs the model server's key, which is harmless for local servers but would expose a paid key to the agent. On Windows and macOS, where v1 has no sandbox, a worker can still reach files outside its working copy, including `.swarm/` in the project folder; the change check catches only edits made inside the working copy.
