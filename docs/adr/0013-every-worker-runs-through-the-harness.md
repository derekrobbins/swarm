# Every worker runs through the harness

ADR 0004 split workers in two. Jobs that need the repository ran as agent sessions, and small jobs (classifying, judging whether a question needs the operator, matching a blind answer) ran as a single direct model call through a separate Model module. We decided that every worker runs through the Harness module type. The Model module type, its contract and the `openai` module are removed, and a skill no longer says what it runs on. A former model-call job is a harness session with no tools and no working copy. This supersedes ADR 0004's rejection of "every worker is an agent session". The rest of ADR 0004 stands: every result is validated by Swarm against a schema defined once, and is retried with the errors and then stalls.

Two ways of invoking models meant two contracts, two modules to configure and test, and two places where model settings, credentials and failures had to be handled. With one way, the harness is the only thing that talks to a model.

## Considered Options

- **Keep direct model calls for small jobs (ADR 0004)**: rejected despite its advantages. A direct call can send the schema to the model server, which constrains the output as it is generated, and it avoids a session's prompt and tool overhead.

## Consequences

Results always arrive through the harness's reporting tool. Most model servers do not constrain tool calls, so small local models will fail validation more often on these jobs than they did with constrained output. `validation_retries` is the safety net. A harness may add constrained output inside its own module later, without the state machine changing. Small jobs carry a session's start-up and prompt overhead. The Harness module type is required whenever the state machine runs any skill.
