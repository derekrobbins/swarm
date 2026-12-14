# Nothing in the state machine is special: questions are items, and commands are part of the machine

The default state machine is meant to be ordinary configuration, but the first implementation still had special cases in code: an action that ran resolution end to end, an action that merged branches and opened pull requests under fixed fact names, an operator action that the answer command keyed off, states with roles (done and rejected), and commands hard-wired into the command line. We decided there are no special states, skills or actions.

- **Questions are items.** A raised question is a child item of the item it concerns, and resolution is ordinary states over it (judge, blind answer, match, agree or ask the operator). The raising item waits in an ordinary waiting state until its questions are answered. Blindness comes from what each step reads, not from code.
- **Actions are generic primitives.** Swarm's own actions (wait, set facts, record a change, verify, merge a branch, publish, wait for a merge into main) are each told in configuration which facts they read and write.
- **No state roles.** Waiting for blockers, children or the operator is expressed as waiting states and requirements. Pickup order favours items closest to any terminal state.
- **Commands are part of the machine.** A configured command creates an item in a state, sets a fact on an item waiting in one of its named states, or moves an item to a state. Only commands about Swarm itself (projects, running, status, history, clearing a stall, overriding impact, testing modules) are built in.

## Considered Options

- **Keep resolution as one built-in action**, which would enforce blind answering in code: rejected because it fixes the shape of a flow in code. Each step is shown only the facts it reads, which gives the same guarantee.
- **A "for each open question" step inside a state**: rejected because it adds a looping construct to the machine. Treating questions as items reuses states, requirements, facts and the orchestrator unchanged.

## Consequences

Questions appear in status and history like any item. More blind answers mean more states, each with its own facts. A configuration that replaces the default machine must also replace or remove the default commands and facts that name its states.
