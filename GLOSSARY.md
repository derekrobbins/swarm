# Swarm

A platform that manages multiple agentic workers through a software development workflow in which requests are expanded, then decomposed until each piece of work is small, well scoped and well defined.

## Language

### Projects

**Project**:
A body of software work registered with Swarm, which owns its items and its repository.
_Avoid_: Repo, workspace

**Repository**:
A version-controlled codebase belonging to a project. A project has exactly one today, but the two are distinct concepts.
_Avoid_: Project (as a synonym)

### Work

**Item**:
A unit of work that can be completed, such as a feature request, bug report, research question, constraint or preference statement.
_Avoid_: Ticket, issue, job, task (as a synonym)

**Item number**:
An item's number within its project, counting from 1. An item is named by its project and its number.
_Avoid_: ID, ticket number

**Kind**:
What an item is (feature, bug, research question, constraint and so on), as distinct from where it is in the flow.
_Avoid_: Type, category

**Impact**:
A score on an item saying how much it matters, which decides what gets picked up first. Child items inherit it from their parent.
_Avoid_: Priority, severity

**Decomposition**:
Splitting an item that is too large into child items, each with its own state. Only items that were not decomposed are implemented directly; research items do not count.
_Avoid_: Breakdown, splitting

**Integration branch**:
The branch that collects the reviewed, verified changes of a top-level item and all its descendants. Swarm merges into it; only the operator merges it into the main branch.
_Avoid_: Feature branch, staging branch

**In-flight work**:
Everything under a top-level item that is not yet finished, including pieces already finished whose changes have not reached the main branch.
_Avoid_: Open work, pending work, work in progress

**Verification**:
A project's own mechanical proof that a change works, such as its tests, run by Swarm itself and never taken on a worker's word.
_Avoid_: CI, checks, validation

**Blocker**:
An item that must be done before another item can be implemented.
_Avoid_: Dependency, prerequisite

**Question**:
Something unresolved about an item, raised together with a set of options and a recommended answer. A question is itself an item, the child of the item it was raised about, and moves through states of its own until it is answered; the item that raised it waits meanwhile. A consequential question is one only the operator may settle.
_Avoid_: Request for human input, clarification, issue

**Blind answer**:
An answer to a question from a worker that was shown the question and the codebase but neither the options nor the recommended answer. If every blind answer agrees with the recommended answer, an inconsequential question is settled without the operator.
_Avoid_: Second opinion, vote

**Fact**:
A piece of information recorded against an item, including a worker's judgment call once it has been made. Each fact is defined once, with its type, by the state machine, so the worker that records it and the workers that read it share one definition.
_Avoid_: Attribute, property, metadata

**Steering document**:
Any file in a project's repository that gives standing direction to workers, such as an agent instructions file, a glossary or a decision record. A constraint or preference item is completed by recording it in one.
_Avoid_: Guidance, rules file, context doc

### Flow

**State machine**:
The definition of how items flow: the kinds an item may be, the facts recorded on items, the states items rest in and the commands the operator uses on them. It is configuration, kept apart from the environment it runs in, such as model servers, modules and profiles.
_Avoid_: Workflow, pipeline, process

**State**:
The queue an item rests in, named for the work it is waiting for. An item rests there until something acts on it; being in a state does not by itself mean work is under way.
_Avoid_: Stage, phase, activity, step (as a synonym)

**Terminal state**:
A state with no work, where an item's flow ends. An item in a terminal state is finished, whichever state it is.
_Avoid_: Final state, end state, done (as a synonym)

**Step**:
One piece of the work a state waits for: either a skill run by a worker, or an action Swarm carries out itself. A state's steps run in order on each transition, and a step may be skipped when its requirements fail.
_Avoid_: Task, job (as synonyms)

**Action**:
A step Swarm carries out itself, without a worker, such as waiting, recording facts, running verification or merging a branch.
_Avoid_: Hook, built-in (as a noun)

**Transition**:
The move of an item from one state to another, made by running the steps of the state it was resting in. A transition ends in the first state the item may enter.
_Avoid_: Step, action, move (as synonyms)

**Requirement**:
A deterministic check on an item's facts that must pass before the item may enter a state, or before a step runs. It never involves a judgment call at the moment it is checked.
_Avoid_: Guard, gate, condition

**Origin**:
The state that raised an item's open questions, and to which the item returns once they are settled.
_Avoid_: Previous state, return state, caller

**Stalled**:
The mark on an item whose work keeps failing or which has no state it may enter. A stalled item is not picked up until the operator clears it; it is not a state.
_Avoid_: Blocked, failed, stuck

**Attention**:
What an item needs when only the operator can move it on: it waits for a command from them, it is stalled, or it waits for something they do outside Swarm, such as merging its integration branch. It is not a state.
_Avoid_: Blocked, needs input, action required

**Claim**:
The mark that work is currently under way on an item. It is separate from the item's state and is released if the work is abandoned.
_Avoid_: Lock, in-progress state, assignment

**Skill**:
A packaged set of instructions for one kind of job, with how its worker runs. Which facts the worker is shown and which it records are set by the state that runs the skill, not by the skill. A skill is never part of a module, and names the tools its worker needs without reference to any particular harness.
_Avoid_: Prompt, role, agent (as a synonym)

**Agent**:
An execution persona that a harness runs. A harness worker runs as one agent, and may dispatch others as subagents within its own session. Agents belong to a harness's configuration, not to the state machine or to a skill.
_Avoid_: Persona, worker (as a synonym), assistant

**Command**:
Something the operator does to items through the state machine: creating an item in a state, answering an item that waits for them by recording a fact on it, or moving an item to a state. Commands are defined by the state machine, like its states; only commands about Swarm itself, such as clearing a stalled item, are built in.
_Avoid_: Action, operation

**Tool**:
An ability granted to a worker, such as reading files, editing files, running commands or searching the web, named independently of any particular harness.
_Avoid_: Capability, permission, function

### Actors

**Worker**:
One narrow job on one item, carried out by a harness session, which ends when the job does. Workers are kept as small as possible so that less capable models stay focused.
_Avoid_: Agent (as a synonym), session, bot

**Model server**:
A service that serves a model for workers to run against. Swarm only connects to model servers; it never hosts or manages them. The number of model servers sets how many workers can run at once.
_Avoid_: Endpoint, provider, backend

**Operator**:
The single human who runs Swarm, proposes items and answers its questions.
_Avoid_: User, human, developer

**Operator interface**:
A way the operator gives commands and reads Swarm's views, such as the command line or the web UI. Every operator interface offers the same commands and decides nothing itself.
_Avoid_: Front end, client, dashboard, console

**Orchestrator**:
The long-running Swarm process that picks up resting items, highest impact first, and dispatches workers to act on them.
_Avoid_: Daemon, scheduler, runner

### Default flow

**Research**:
The work of establishing facts an item depends on, from either the codebase or the web. Nothing may rest on what a model remembers from training. Each piece of research is its own item, a child of the item that requested it.
_Avoid_: Investigation, discovery

**Research request**:
What expansion asks to have established for an item, why, and whether the codebase or the web is the source. Each request becomes one research item.
_Avoid_: Unknown, research task

**Research round**:
One batch of research items an item waits for between two expansions. An item has a limited number of rounds; requests still outstanding at the limit are recorded on it as unresearched.
_Avoid_: Iteration, pass

**Finding**:
A claim established by research, together with its source and a verbatim quote from that source. A finding whose quote cannot be found in its source is discarded.
_Avoid_: Insight, note, answer

**Expansion**:
The work of turning a terse request into a full description of the intended behaviour, built only from the request, findings and settled answers. Each expansion also makes the research requests for what is still missing, so expansion and research alternate until expansion needs nothing more.
_Avoid_: Elaboration, refinement

**Architecture grilling**:
The work of raising questions about an item's structure, scope, scale, infrastructure and tech stack.
_Avoid_: Design review, arch review

**Grilling**:
The work of raising questions about an item's behaviour, UI, cohesiveness and remaining detail, once architecture grilling has raised none.
_Avoid_: Review, interrogation, Q&A

**Resolution**:
The work of settling an item's questions without the operator where that is safe, and passing the rest to the operator.
_Avoid_: Triage, auto-answer

**Recording**:
The work of judging which of an item's settled answers deserve a decision record or a glossary entry, and drafting them, before the item is specified.
_Avoid_: Documentation, write-up

### Modules

**Module type**:
A capability Swarm relies on, such as Version Control or Harness. Version Control is required by every state machine; any other module type is required only when the state machine uses it.
_Avoid_: Plugin type, interface, service

**Module**:
A deterministic integration with existing software that provides one or more module types, such as Git for Version Control. Every module, whether it comes with Swarm or is shared, is packaged in the same standard format. A module may also supply checks and tools, but never skills.
_Avoid_: Plugin, implementation, adapter, driver

**Profile**:
A named set of settings for a module, held in the central configuration. A project picks a profile by name and never holds module settings or credentials itself.
_Avoid_: Override, environment, account

**Version Control**:
The always-required module type for keeping a repository's history locally: creating it, branching, committing and merging.
_Avoid_: Git (as a synonym), source control

**Code Hosting**:
The optional module type for publishing a repository remotely and proposing changes to it as pull requests.
_Avoid_: GitHub (as a synonym), forge, remote

**Harness**:
The module type that runs every worker, as a session with the tools its skill allows, such as Pi. Required when the state machine runs any skill.
_Avoid_: Agent (for the module type), worker (as a synonym), assistant

**Web Search**:
The module type that lets workers search the web and fetch pages. Required when any worker is given the web search tool.
_Avoid_: Browser, internet access

**Sandbox**:
The optional module type that confines a harness worker to its own working copy, hiding the rest of the operator's files.
_Avoid_: Container, jail, isolation

**Issue Tracking**:
The optional module type for mirroring items outward as issues. It reflects items; it is never where they are decided.
_Avoid_: Tickets, backlog

**Project Management**:
The optional module type for mirroring items and their states outward onto a board.
_Avoid_: Board, kanban

### Configuration

**Central configuration**:
The operator's own complete configuration, kept in the central configuration directory, together with the state machine it names. Nothing lies under it; a project's configuration and its changes to the state machine merge over it, state by state.
_Avoid_: Global config, base configuration, user config

**Included configuration**:
The configuration that ships with Swarm, which `swarm init` copies to become the operator's central configuration. Once copied, the copy is the operator's and the included configuration no longer applies.
_Avoid_: Default set, defaults, defaults layer
