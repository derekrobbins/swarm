---
status: accepted (supersedes the "schema defined once in Swarm" part of ADR 0004)
---

# Facts are defined once by the state machine, not by skills

ADR 0004 gave every worker's result a schema, and the first implementation had each skill declare its own result fields and inputs. One fact was then described twice: as an output in the skill that records it and as an input in every skill that reads it. Skills also carried part of the flow. We decided that the state machine's configuration holds a facts table defining each fact once (its type, its description, and for a few types such as questions what they create), that each step running a skill names the facts it reads and writes, and that Swarm builds the result schema for a run from those definitions. A skill keeps only its instructions and how its worker runs.

## Considered Options

- **Skills declare inputs and results** (the first implementation): rejected because a fact had as many definitions as skills that touched it, and swapping a skill could silently change what a fact means.
- **Schemas per state rather than per fact**: rejected because the same fact is written in one state and read in others, so it would still be defined more than once.

## Consequences

Validation, retries and Swarm's own checking of results (ADR 0004) are unchanged. Changing a fact's description changes what every worker writing it is asked for. A skill that declares `inputs` or `result` is refused with a pointer to `reads` and `writes`.
