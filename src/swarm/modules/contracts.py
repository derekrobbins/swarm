"""Module types and the contracts a module must honour to provide them.

Every call takes and returns plain data only (str, int, float, bool, None, list, dict),
so a module could later be hosted outside Swarm's process without changing.
"""

from __future__ import annotations

from typing import Any, Protocol

VERSION_CONTROL = "version_control"
AGENT = "agent"
MODEL = "model"
WEB_SEARCH = "web_search"
CODE_HOSTING = "code_hosting"
ISSUE_TRACKING = "issue_tracking"
PROJECT_MANAGEMENT = "project_management"
SANDBOX = "sandbox"

# The contract version Swarm speaks for each module type. A module declaring any
# other version is refused at startup.
CONTRACT_VERSIONS: dict[str, int] = {
    VERSION_CONTROL: 1,
    AGENT: 1,
    MODEL: 1,
    WEB_SEARCH: 1,
    CODE_HOSTING: 1,
    ISSUE_TRACKING: 1,
    PROJECT_MANAGEMENT: 1,
    SANDBOX: 1,
}

REQUIRED_TYPES = (VERSION_CONTROL, AGENT, MODEL, WEB_SEARCH)
OPTIONAL_TYPES = (CODE_HOSTING, ISSUE_TRACKING, PROJECT_MANAGEMENT, SANDBOX)
ALL_TYPES = REQUIRED_TYPES + OPTIONAL_TYPES

# Abstract tool names a skill may declare. Agent modules map the first three to their own
# tools; search_web is served by Swarm through the Web Search module.
READ_FILES = "read_files"
EDIT_FILES = "edit_files"
RUN_COMMANDS = "run_commands"
SEARCH_WEB = "search_web"
ABSTRACT_TOOLS = (READ_FILES, EDIT_FILES, RUN_COMMANDS, SEARCH_WEB)

Data = dict[str, Any]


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


class Agent(Protocol):
    def run(self, request: Data) -> Data:
        """Run one worker as an agent session.

        request: {run_id, instructions, inputs, feedback, tools: [abstract names],
        bridged_tools: [{name, description, parameters}], tool_bridge: {url, token} | None,
        working_copy, scratch, schema, time_limit, server: {url, api_key},
        model: {id, context_window, thinking}, command_prefix: [str], environment: {name: value}}

        The worker process starts with exactly `environment` (the operator's allow-listed
        variables) plus whatever the module itself sets; never the orchestrator's own environment.

        Returns {"ok": True, "result": {...}, "log": str} or {"ok": False, "error": str, "log": str}.
        """
        ...

    def cancel(self, run_id: str) -> None: ...


class Model(Protocol):
    def call(self, request: Data) -> Data:
        """One model call. request: {run_id, instructions, inputs, feedback, schema, time_limit,
        server: {url, api_key}, model: {id, context_window, thinking}}. Returns as Agent.run."""
        ...


class WebSearch(Protocol):
    def search(self, query: str, limit: int) -> list[Data]:
        """Returns [{title, url, snippet}]."""
        ...

    def fetch(self, url: str) -> Data:
        """Returns {url, content}: the page as retrieved, as text."""
        ...


class CodeHosting(Protocol):
    def publish(self, repository: str, name: str) -> Data: ...
    def push(self, repository: str, branch: str) -> None: ...
    def open_pull_request(self, repository: str, branch: str, base: str, title: str, body: str) -> Data:
        """Returns {"id": str, "url": str}."""
        ...

    def update_pull_request(self, repository: str, pr_id: str, title: str, body: str) -> None: ...
    def is_merged(self, repository: str, pr_id: str) -> bool: ...


class IssueTracking(Protocol):
    def mirror_issue(self, repository: str, item: Data, external_id: str | None) -> Data:
        """Create or update the issue for item. Returns {"external_id": str}."""
        ...


class ProjectManagement(Protocol):
    def mirror_card(self, repository: str, item: Data, columns: list[str], external_id: str | None) -> Data:
        """Place item on the board in the column named after its state. Returns {"external_id": str}."""
        ...


class Sandbox(Protocol):
    def available(self) -> bool: ...

    def command_prefix(self, working_copy: str, writable: list[str], read_only: list[str]) -> list[str]:
        """The command words to put before a worker's command so it can write only inside
        working_copy and writable, cannot write read_only, and cannot see the operator's home."""
        ...
