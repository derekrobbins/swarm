"""Module types and the contracts a module must honour to provide them.

This file states each contract once: the calls, and the shape of everything that crosses
the seam. Swarm's own calls are type-checked against it, and the shared contract suites in
swarm/contracts check every module against it.

Every call takes and returns plain data only (str, int, float, bool, None, list, dict),
so a module could later be hosted outside Swarm's process without changing.
"""

from __future__ import annotations

from typing import Any, Final, NotRequired, Protocol, TypedDict

VERSION_CONTROL: Final = "version_control"
HARNESS: Final = "harness"
WEB_SEARCH: Final = "web_search"
CODE_HOSTING: Final = "code_hosting"
ISSUE_TRACKING: Final = "issue_tracking"
PROJECT_MANAGEMENT: Final = "project_management"
SANDBOX: Final = "sandbox"

# The contract version Swarm speaks for each module type. A module declaring any
# other version is refused at startup.
CONTRACT_VERSIONS: dict[str, int] = {
    VERSION_CONTROL: 1,
    HARNESS: 1,
    WEB_SEARCH: 1,
    CODE_HOSTING: 1,
    ISSUE_TRACKING: 1,
    PROJECT_MANAGEMENT: 1,
    SANDBOX: 1,
}

# Which of these a project needs follows from its state machine (see swarm.engine.required_module_types).
ALL_TYPES: tuple[str, ...] = (VERSION_CONTROL, HARNESS, WEB_SEARCH, CODE_HOSTING, ISSUE_TRACKING, PROJECT_MANAGEMENT, SANDBOX)

# Abstract tool names a skill may declare. Harness modules map the first three to their own
# tools; search_web is served by Swarm through the Web Search module.
READ_FILES: Final = "read_files"
EDIT_FILES: Final = "edit_files"
RUN_COMMANDS: Final = "run_commands"
SEARCH_WEB: Final = "search_web"
ABSTRACT_TOOLS = (READ_FILES, EDIT_FILES, RUN_COMMANDS, SEARCH_WEB)

Data = dict[str, Any]


# Version Control


class VersionControl(Protocol):
    def create_repository(self, path: str) -> Data:
        """Initialise a repository at path with one commit. Returns {"main_branch": str}."""
        ...

    def create_branch(self, repository: str, branch: str, from_ref: str) -> None: ...
    def delete_branch(self, repository: str, branch: str) -> None: ...
    def branch_exists(self, repository: str, branch: str) -> bool: ...
    def head(self, repository: str, ref: str) -> str: ...

    def create_working_copy(self, repository: str, path: str, ref: str, on_branch: bool) -> None:
        """Make a working copy at path. on_branch: check ref out as a branch to commit to;
        otherwise a throwaway copy of ref."""
        ...

    def remove_working_copy(self, repository: str, path: str) -> None: ...
    def list_working_copies(self, repository: str) -> list[str]: ...

    def commit(self, working_copy: str, message: str) -> Data:
        """Commit every change in the working copy. Returns {"commit": sha or None}."""
        ...

    def changed_paths(self, repository: str, base: str, head: str) -> list[str]:
        """Paths touched by the change from base to head."""
        ...

    def uncommitted_paths(self, working_copy: str) -> list[str]: ...
    def diff(self, repository: str, base: str, head: str) -> str: ...

    def merge(self, repository: str, source: str, target: str, scratch: str, message: str) -> Data:
        """Merge branch source into branch target. Returns {"merged": bool, "conflicts": [paths]}.
        On conflict target is left unchanged. scratch is a free path the module may use."""
        ...

    def is_merged(self, repository: str, branch: str, into: str) -> bool: ...


# Workers: Harness


class RunContext(TypedDict):
    """Which run this is, for a module's own log. A module behaves the same whatever it says."""

    skill: str
    item_number: int
    project: str
    state: str


class ServerRef(TypedDict):
    """The model server a worker runs against. Only a worker's own process may be given the key."""

    url: str
    api_key: str | None


class ModelRef(TypedDict):
    id: str
    context_window: int
    thinking: str | None


class BridgedTool(TypedDict):
    """A tool that runs in Swarm's process, offered to a harness worker by name."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema of its arguments


class ToolBridgeRef(TypedDict):
    """Where a worker calls its bridged tools, and the token that is valid for this run and
    these tools only.

    A call is `POST url` with header `Authorization: Bearer <token>` and JSON body
    `{"name": <tool>, "args": {...}}`. The answer is JSON: `{"result": ...}`, or
    `{"error": <message>}` when the tool failed. A tool the run was not offered is refused
    with status 403.
    """

    url: str
    token: str


class HarnessRequest(TypedDict):
    """One worker's job as a tool-using session in a working copy."""

    run_id: str
    context: RunContext
    instructions: str  # the skill's instructions
    inputs: str  # the facts the step reads, rendered as text
    feedback: str | None  # what was wrong with the worker's previous result, when it is asked again
    schema: dict[str, Any]  # the JSON Schema the result must match; Swarm validates the result itself
    time_limit: float  # seconds; the module ends the run at this limit, and Swarm ends it soon after if it does not
    server: ServerRef
    model: ModelRef
    tools: list[str]  # abstract tool names the module maps to its own tools
    bridged_tools: list[BridgedTool]  # offered to the worker by name, and called through tool_bridge
    tool_bridge: ToolBridgeRef | None  # None when there are no bridged tools
    working_copy: str  # the worker's process starts in this directory; a skill with no working copy is given its scratch directory
    scratch: str  # a directory for this run's own files; with the module's own directory, the only place to keep files the worker is pointed at
    command_prefix: list[str]  # command words the worker's process is started behind (a Sandbox's confinement)
    environment: dict[str, str]  # the only variables of the operator's the worker's process may be given
    options: dict[str, Any]  # the step's options, as given; the manifest declares which a module accepts


class Outcome(TypedDict):
    """How a worker's run ended: `{"ok": True, "result": {...}, "log": str}`, or
    `{"ok": False, "error": str, "log": str}`. A run that fails is never an exception."""

    ok: bool
    result: NotRequired[Any]
    error: NotRequired[str]
    log: NotRequired[str]


class Harness(Protocol):
    def run(self, request: HarnessRequest) -> Outcome:
        """Run one worker as a harness session and return how it ended.

        The worker's process starts in `working_copy`, behind `command_prefix`, with exactly
        `environment` plus whatever the module itself adds; never with the orchestrator's
        own environment (ADR 0007). It reaches each of `bridged_tools` through
        `tool_bridge`. The run counts as ok only when the worker reported a result.
        """
        ...

    def cancel(self, run_id: str) -> None:
        """End the run with this id promptly; its `run` then returns a failure."""
        ...


class ChecksOptions(Protocol):
    """What a module may also supply when its manifest declares options."""

    def check_options(self, options: Data) -> list[str]:
        """Every problem with these options; empty if none. Called when a project is
        checked, before any worker runs."""
        ...


class ChecksStart(Protocol):
    """What a Harness module may also supply: a quick command that succeeds only when its
    program starts, such as `pi --version`. Swarm runs it at startup the way it runs a worker,
    behind the Sandbox with the workers' environment, and refuses to start if it fails."""

    def start_command(self) -> list[str]: ...


# Web Search


class WebSearch(Protocol):
    def search(self, query: str, limit: int) -> list[Data]:
        """Returns [{title, url, snippet}]."""
        ...

    def fetch(self, url: str) -> Data:
        """Returns {url, content}: the page as retrieved, as text."""
        ...


# Code Hosting


class CodeHosting(Protocol):
    def publish(self, repository: str, name: str) -> Data: ...
    def push(self, repository: str, branch: str) -> None: ...
    def open_pull_request(self, repository: str, branch: str, base: str, title: str, body: str) -> Data:
        """Returns {"id": str, "url": str}."""
        ...

    def update_pull_request(self, repository: str, pr_id: str, title: str, body: str) -> None: ...
    def is_merged(self, repository: str, pr_id: str) -> bool: ...


# Mirroring: Issue Tracking and Project Management


class MirroredItem(TypedDict):
    """An item as it is mirrored outward."""

    number: int  # the item number, counted within its project
    project: str
    title: str  # the item's title, or the first line of its request
    request: str
    kind: str | None
    impact: int | None
    state: str
    stalled: bool
    stalled_reason: str | None
    parent_number: int | None
    finished: bool  # its state is terminal


class IssueTracking(Protocol):
    def mirror_issue(self, repository: str, item: MirroredItem, external_id: str | None) -> Data:
        """Create or update the issue for item. Returns {"external_id": str}."""
        ...


class ProjectManagement(Protocol):
    def mirror_card(self, repository: str, item: MirroredItem, columns: list[str], external_id: str | None) -> Data:
        """Place item on the board in the column named after its state. Returns {"external_id": str}."""
        ...


# Sandbox


class Sandbox(Protocol):
    def available(self) -> bool: ...

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        """The command words to put before a worker's command so it can write only inside
        working_copy and writable, can read but not write read_only, and cannot see anything
        else in the operator's home. A read_only path is shown even when it lies in that home:
        Swarm lists the Harness module's own directory there."""
        ...


class ExplainsHidden(Protocol):
    """What a Sandbox module may also supply, so a refusal can say how to fix it."""

    def hidden(self, path: str) -> str | None:
        """Why a worker cannot see this path and what setting would show it, or None if it can."""
        ...


# What any module may also supply, declared in its manifest


class RelatedItem(TypedDict):
    state: str
    via: str | None  # the fact that created the child, or made the blocker


class CheckedItem(TypedDict):
    """An item as a module's check sees it: its recorded facts and its relations."""

    number: int  # the item number, counted within its project
    kind: str | None
    state: str
    impact: int | None
    parent_number: int | None
    origin: str | None
    depth: int
    facts: dict[str, Any]
    children: list[RelatedItem]
    blockers: list[RelatedItem]


class SuppliesChecks(Protocol):
    def check(self, name: str, item: CheckedItem, arg: Any) -> bool:
        """Whether the item passes the check the manifest declares as `name`, used in
        requirements as "<module>.<name>". Deterministic: the same item, the same answer."""
        ...


class SuppliesTools(Protocol):
    def call_tool(self, name: str, args: Data) -> Any:
        """Run the tool the manifest declares as `name` for a worker, in Swarm's process,
        and return plain data."""
        ...
