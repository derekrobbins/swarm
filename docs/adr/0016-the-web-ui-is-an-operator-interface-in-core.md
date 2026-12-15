# The web UI is an operator interface in core, not a module

Issue #25 asks for an optional web UI that shows items and lets the operator answer questions. Swarm already has an extension point for showing items elsewhere (the Project Management module type), and ADRs 0009 and 0012 keep anything particular out of core, so a module or a separate package is what a reader would expect. We decided the web UI is a second operator interface: `swarm.web`, a peer of the command line in the `swarm` package, calling the same `Swarm` facade. `swarm run` serves it when the central configuration's `web` key says so. It names no state, skill, fact or module. It builds every form and button from the state machine's command definitions, so a replaced machine gets a working UI with no code change.

## Considered Options

- **A module, under Project Management or a new module type**: rejected because a module takes and returns plain data (ADR 0007) and a mirror never decides anything (ADR 0001). A UI that answers questions has to call back into Swarm to run commands, which inverts that contract.
- **A separate distribution, found through configuration**: rejected because core would need a new extension point to find it. The UI is generic over the machine, so it is no more a default than the command line is.
- **Its own process, such as `swarm web`**: rejected because it is a second thing to start, and it would need a new way to tell whether the orchestrator is running. With one process, the page being up means Swarm is running.
- **A web framework and a built front end**: rejected because it adds Python dependencies and a Node toolchain for one operator's view of a few hundred items. The UI uses the standard library's HTTP server, as the tool bridge does, with server-rendered pages and plain JavaScript.
- **Marking in code which actions wait for the operator**: rejected because it would cover only those actions. A state says it in the machine with an `attention` key, which works for any state an operator invents.

## Consequences

- `web` is a required key that only the central `config.yaml` may hold, because a project's repository must not open a listening socket (ADR 0007). An existing central configuration is refused until it adds the key (ADR 0012). The included configuration ships `web: null`.
- Anyone who reaches the UI acts as the operator. It listens on the loopback address with no login, and refuses any other address unless the configuration names a token. Every request is checked for its `Host` (a wildcard host, `0.0.0.0` or `::`, accepts any, since the name the browser used cannot be known, and relies on its token), and every request that changes anything for its origin, because any page the operator's browser visits can otherwise post to a loopback port. Swarm serves plain HTTP only.
- The UI is down whenever the orchestrator is stopped; the command line still works. A project with work under way cannot be removed from the page, because removal needs the orchestrator stopped.
- A command or view belongs in the `Swarm` facade, so that both interfaces get it. Which items need attention is worked out there, and `swarm status` shows it too.
- The endpoints the page uses are internal and may change. `swarm status --json` and `swarm history --json` remain the interface for scripts.
