# States are passive queues and requirements are deterministic

A state could mean "this work is being done now" or "this item is waiting for this work". We decided a state is a passive queue named for the work an item is waiting for: the item rests there until the orchestrator picks it up, the work happens on the transition, and "a worker is on it" is a separate claim, not a state. Entry to a state is governed by requirements, which are always deterministic checks on facts recorded against the item; any judgment call is made by a worker during a transition and recorded as a fact first. After a worker finishes, Swarm moves the item to the first valid target state whose requirements pass.

We chose this because the state machine then never calls an LLM: the same facts always produce the same transition, it can be tested without agents, a crashed worker loses only its claim, and the requirements themselves do the routing.

## Considered Options

- **Active states** (entering a state starts the work): rejected because a crash leaves an item in a state that claims work is under way, and "in progress" becomes entangled with "what comes next".
- **LLM-judged requirements**: rejected because transitions would be unrepeatable and untestable, which matters more when workers run on less capable local models.

## Consequences

Every judgment that affects routing must be written down as a fact in a form a check can read. If no target's requirements pass, the item is flagged for the operator rather than guessed at.
