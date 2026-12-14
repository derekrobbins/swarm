# Workers return schema-validated results, and not every worker is an agent

_Partly superseded by ADR 0013: every worker now runs through the harness, so the split between agent sessions and direct model calls below no longer holds. Validation, retries and stalling still stand._

Requirements read facts, so every worker must hand back something machine-checkable, and Swarm targets local models whose free-form output and tool calls cannot be trusted to be well formed. We decided that every worker's result has a schema defined once in Swarm, that Swarm validates every result itself before recording any fact, and that a result which fails validation is retried a bounded number of times with the errors fed back and then stalls the item. Jobs that need no access to the repository (classifying an item, judging whether a question needs the operator, matching a blind answer to an option) are a single direct model call with the schema sent to the model server, not an agent session.

Swarm only connects to model servers and never hosts them, so it cannot assume a server enforces a schema; some enforce it for direct calls but not for an agent's tool calls, and some not at all. Sending the schema is therefore an optimisation, and Swarm's own validation is the guarantee.

## Considered Options

- **Every worker is an agent session**: rejected because an agent's report arrives as a tool call, which most servers leave unconstrained, and each session carries prompt and tool overhead that a small job does not need.
- **A second model repairs output that failed validation**: rejected because it can invent or alter values to make the output validate, and a wrong but valid fact is worse than a failure when requirements trust facts.
- **Parsing a worker's prose**: rejected because it puts model-dependent text handling inside Swarm's core.

## Consequences

The Agent module's contract is "given a skill, its inputs and a result schema, return a validated result or a failure". The agent in use must be able to enforce or at least check that schema; for Pi this means Swarm ships a small extension that registers a reporting tool.
