"""Harness: each worker is one non-interactive Pi process.

Facts about Pi this relies on (read from its documentation at 1.10.0): it has no Python
interface, so it runs as a subprocess in JSON mode; it does not signal a failed model
response through its exit code and has no limit on turns or time, so this module reads the
event stream and ends the process at the time limit; it assumes a large context window, so
the model's window and compaction settings are declared; project trust must be given
explicitly when non-interactive; it relies on the server's native tool calling; and it
refuses a provider without a key, so a model server that needs none is given a dummy one.
Each worker gets its own agent and session directories, so the operator's Pi setup is untouched.

A worker may run as an agent (ADR 0014): a persona the operator writes in the directory the
`agents` setting names, one <name>.md file each, chosen by a step's `agent` option. Its YAML
front matter gives a `description`, optionally the `tools` it keeps (in Pi's tool names; it
can only narrow the skill's tools, never widen them) and optionally the `agents` it may hand
tasks to. Its body is the persona. It never names a model: the step chooses that. Pi has no
subagents of its own, so the extension offers a dispatch tool that runs each subagent as a
child Pi process, one at a time, on the worker's model and inside its process group, so the
worker's time limit ends them too. Subagents are one level deep and only the worker reports.

A Sandbox may hide everything from a worker but its working copy, its scratch directory
and this module's own directory, which Swarm asks it to show read-only. So every file Pi
is pointed at is either written into scratch or, like the extension, part of this module.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

EXTENSION = Path(__file__).with_name("swarm-extension.js")
REPORT_TOOL = "swarm_report"
NO_KEY = "no-key"
LOG_TAIL = 60_000

TOOL_MAP = {
    "read_files": ["read", "grep", "find", "ls"],
    "edit_files": ["edit", "write"],
    "run_commands": ["powershell"] if sys.platform == "win32" else ["bash"],
}
DISPATCH_TOOL = "dispatch_agent"
# The Pi tools an agent may keep. Both shells are named, so one agent file serves every platform.
AGENT_TOOLS = {"read", "grep", "find", "ls", "edit", "write", "bash", "powershell"}
AGENT_KEYS = {"description", "tools", "agents"}
AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
FRONT_MATTER = re.compile(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n(.*))?\Z", re.S)


class AgentError(Exception):
    """An agent a worker cannot run as."""


@dataclass(frozen=True)
class Agent:
    name: str
    description: str
    persona: str
    tools: list[str] | None  # None keeps every tool the skill gives
    agents: list[str]  # the subagents it may dispatch


def _names(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def read_agent(directory: Path | None, name: Any) -> Agent:
    """The agent `name` in `directory`, refused unless its file is in the agent file format."""
    if directory is None:
        raise AgentError(f"no agent named {name!r}: the pi profile sets no agents directory")
    if not isinstance(name, str) or not AGENT_NAME.fullmatch(name):
        raise AgentError(f"no agent named {name!r}: an agent's name is letters, digits, '.', '-' and '_'")
    path = directory / f"{name}.md"
    if not path.is_file():
        raise AgentError(f"no agent named {name!r} in {directory}")
    where = f"agent {name!r} ({path})"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise AgentError(f"{where} cannot be read: {e}") from e
    match = FRONT_MATTER.match(text)
    if match is None:
        raise AgentError(f"{where}: an agent file starts with YAML front matter between --- lines")
    try:
        front = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as e:
        raise AgentError(f"{where}: its front matter is not valid YAML: {e}") from e
    if not isinstance(front, dict):
        raise AgentError(f"{where}: its front matter must be a mapping")
    if "model" in front:
        raise AgentError(f"{where} names a model, but an agent never chooses its model (the step does); remove model")
    unknown = sorted(str(k) for k in set(front) - AGENT_KEYS)
    if unknown:
        raise AgentError(f"{where}: unknown keys in its front matter: {', '.join(unknown)} "
                         "(it may give description, tools and agents)")
    description = front.get("description")
    if not isinstance(description, str) or not description.strip():
        raise AgentError(f"{where}: its front matter needs a description")
    tools = front.get("tools")
    if tools is not None:
        if not _names(tools):
            raise AgentError(f"{where}: tools must be a list of Pi tool names")
        strange = [t for t in tools if t not in AGENT_TOOLS]
        if strange:
            raise AgentError(f"{where}: tools names {', '.join(strange)}, which Pi does not have "
                             f"(it may name {', '.join(sorted(AGENT_TOOLS))})")
    agents = front.get("agents") or []
    if not _names(agents):
        raise AgentError(f"{where}: agents must be a list of agent names")
    persona = (match.group(2) or "").strip()
    if not persona:
        raise AgentError(f"{where} has no persona; write it after the front matter")
    return Agent(name=name, description=description.strip(), persona=persona, tools=tools, agents=agents)


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace local $refs with their definitions, for validators without $ref support."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node and node["$ref"].startswith("#/$defs/"):
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def parse_events(lines: list[bytes]) -> dict[str, Any]:
    """What a run produced: the reported result, if any, and why it failed otherwise."""
    started: dict[str, Any] = {}
    report: Any = None
    error: str | None = None
    for raw in lines:
        try:
            event = json.loads(raw.decode("utf-8", errors="replace").rstrip("\r"))
        except json.JSONDecodeError:
            continue
        t = event.get("type")
        if t == "tool_execution_start" and event.get("toolName") == REPORT_TOOL:
            started[event.get("toolCallId")] = event.get("args")
        elif t == "tool_execution_end" and event.get("toolName") == REPORT_TOOL:
            if not event.get("isError") and event.get("toolCallId") in started:
                report = started[event["toolCallId"]]
        elif t == "message_end":
            msg = event.get("message") or {}
            if msg.get("role") == "assistant" and msg.get("stopReason") == "error":
                error = msg.get("errorMessage") or "the model server failed the response"
        elif t == "auto_retry_end" and event.get("success") is False:
            error = event.get("finalError") or error
    return {"report": report, "error": error}


class Pi:
    def __init__(self, settings: dict[str, Any]):
        self.command = list(settings.get("command") or ["pi"])
        self.extra_args = list(settings.get("extra_args") or [])
        self.max_output_tokens = int(settings.get("max_output_tokens") or 16384)
        self.agents_dir = Path(settings["agents"]) if settings.get("agents") else None
        self._procs: dict[str, subprocess.Popen[bytes]] = {}
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()

    def start_command(self) -> list[str]:
        """Run by Swarm at startup the way it runs a worker, to prove Pi and Node start there."""
        return [*self.command, "--version"]

    def check_options(self, options: dict[str, Any]) -> list[str]:
        """Why a worker could not run as the agent `options` names, if it could not: the agent
        and each subagent it lists must be in the agent file format, and subagents may not
        list agents of their own."""
        name = options.get("agent")
        if name is None:
            return []
        try:
            agent = read_agent(self.agents_dir, name)
        except AgentError as e:
            return [str(e)]
        problems = []
        for sub in agent.agents:
            try:
                subagent = read_agent(self.agents_dir, sub)
            except AgentError as e:
                problems.append(f"agent {name!r} lists subagent {sub!r}: {e}")
                continue
            if subagent.agents:
                problems.append(f"agent {name!r} lists subagent {sub!r}, which lists agents of its own; "
                                "subagents are one level deep")
        return problems

    def _agent(self, options: dict[str, Any]) -> tuple[Agent | None, list[Agent]]:
        """The agent a worker runs as, if any, and the subagents it may dispatch."""
        if options.get("agent") is None:
            return None, []
        problems = self.check_options(options)
        if problems:
            raise AgentError("; ".join(problems))
        agent = read_agent(self.agents_dir, options["agent"])
        return agent, [read_agent(self.agents_dir, sub) for sub in agent.agents]

    def _prepare(self, request: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
        agent, subagents = self._agent(request.get("options") or {})
        scratch = Path(request["scratch"])
        agent_dir, session_dir = scratch / "pi-agent", scratch / "pi-sessions"
        agent_dir.mkdir(parents=True, exist_ok=True)
        session_dir.mkdir(parents=True, exist_ok=True)
        model, server = request["model"], request["server"]
        window = int(model["context_window"])
        provider: dict[str, Any] = {
            "baseUrl": server["url"],
            "api": "openai-completions",
            "models": [{
                "id": model["id"], "contextWindow": window, "reasoning": bool(model.get("thinking")),
                "maxTokens": min(self.max_output_tokens, max(1024, window // 4)),
            }],
        }
        if server.get("api_key"):
            provider["apiKey"] = "$SWARM_MODEL_API_KEY"
            provider["authHeader"] = True
        else:
            # Pi will not run a provider it has no key for. For a server that needs none its
            # documentation says to give a dummy key, which the server ignores.
            provider["apiKey"] = NO_KEY
        (agent_dir / "models.json").write_text(json.dumps({"providers": {"swarm": provider}}), encoding="utf-8")
        settings = {
            "defaultProjectTrust": "never",
            "compaction": {"enabled": True, "reserveTokens": max(1024, window // 8), "keepRecentTokens": max(1024, window // 4)},
        }
        (agent_dir / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        schema_file = scratch / "result-schema.json"
        schema_file.write_text(json.dumps(inline_refs(request["schema"])), encoding="utf-8")
        tools_file = scratch / "bridged-tools.json"
        tools_file.write_text(json.dumps(request.get("bridged_tools") or []), encoding="utf-8")

        # The skill's tools are the ceiling: an agent may keep fewer of them, never more.
        native = list(dict.fromkeys(t for abstract in request.get("tools") or [] for t in TOOL_MAP.get(abstract, [])))
        if agent is not None and agent.tools is not None:
            native = [t for t in native if t in agent.tools]
        subagents_file = ""
        if subagents:
            subagents_file = str(scratch / "subagents.json")
            Path(subagents_file).write_text(json.dumps({
                s.name: {"description": s.description, "prompt": s.persona,
                         "tools": [t for t in native if s.tools is None or t in s.tools]}
                for s in subagents
            }), encoding="utf-8")
        tools = [REPORT_TOOL, *native, *(t["name"] for t in request.get("bridged_tools") or [])]
        if subagents:
            tools.append(DISPATCH_TOOL)
        system = request["instructions"] + (
            f"\n\nWhen you have finished, call {REPORT_TOOL} once with your result as its arguments. "
            "Your work only counts once it is reported."
        )
        if agent is not None:
            system = agent.persona + "\n\n" + system
        prompt = request["inputs"]
        if request.get("feedback"):
            prompt += "\n\n## Your previous result was rejected\n\n" + request["feedback"]
        # What the worker and its subagents share: the model, its server and Pi's isolation.
        shared = [
            "--mode", "json", "-p", "--agent-dir", str(agent_dir),
            "--provider", "swarm", "--model", model["id"],
            "--no-extensions",
            "--no-skills", "--no-prompt-templates", "--no-themes", "--no-mcp",
            "--no-approve", "--offline",
        ]
        if model.get("thinking"):
            shared += ["--thinking", str(model["thinking"])]
        args = [
            *shared, "--session-dir", str(session_dir), "-e", str(EXTENSION),
            "--tools", ",".join(dict.fromkeys(tools)),
            "--system-prompt", system,
        ]
        cmd = [*request.get("command_prefix", []), *self.command, *self.extra_args, *args, "--", prompt]
        # A subagent starts inside the worker's sandbox, so without its command prefix. It loads
        # no extension, so it can neither report nor dispatch, and keeps no session.
        subagent_cmd = [*self.command, *self.extra_args, *shared, "--no-session"] if subagents else []
        bridge = request.get("tool_bridge") or {}
        env = {
            **request.get("environment", {}),
            "PI_OFFLINE": "1",
            "SWARM_RESULT_SCHEMA": str(schema_file),
            "SWARM_TOOLS": str(tools_file),
            "SWARM_TOOL_BRIDGE": bridge.get("url", ""),
            "SWARM_TOOL_TOKEN": bridge.get("token", ""),
            "SWARM_MODEL_API_KEY": server.get("api_key") or "",
            "SWARM_SUBAGENTS": subagents_file,
            "SWARM_PI_COMMAND": json.dumps(subagent_cmd) if subagent_cmd else "",
        }
        return cmd, env

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        run_id = str(request["run_id"])
        try:
            cmd, env = self._prepare(request)
        except AgentError as e:
            agent = (request.get("options") or {}).get("agent")
            return {"ok": False, "error": f"cannot run as agent {agent!r}: {e}", "log": ""}
        stderr_path = Path(request["scratch"]) / "pi-stderr.log"
        popen_kw: dict[str, Any] = {}
        if sys.platform == "win32":
            popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        else:
            popen_kw["start_new_session"] = True
        with open(stderr_path, "wb") as stderr:
            try:
                proc: subprocess.Popen[bytes] = subprocess.Popen(  # type: ignore[assignment]
                    cmd, cwd=request["working_copy"], env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=stderr, **popen_kw,
                )
            except OSError as e:
                return {"ok": False, "error": f"could not start Pi: {e}", "log": ""}
            with self._lock:
                self._procs[run_id] = proc
            lines: list[bytes] = []
            reader = threading.Thread(target=self._read, args=(proc, lines), daemon=True)
            reader.start()
            deadline = time.monotonic() + float(request.get("time_limit") or 600)
            timed_out = False
            while proc.poll() is None:
                if time.monotonic() > deadline:
                    timed_out = True
                    self._kill(proc)
                    break
                with self._lock:
                    if run_id in self._cancelled:
                        break
                time.sleep(0.05)
            proc.wait()
            reader.join(5)
            with self._lock:
                self._procs.pop(run_id, None)
                cancelled = run_id in self._cancelled
        log = b"\n".join(lines).decode("utf-8", errors="replace")[-LOG_TAIL:]
        stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace")[-4000:]
        if stderr_text:
            log += "\n--- stderr ---\n" + stderr_text
        if cancelled:
            return {"ok": False, "error": "cancelled", "log": log}
        if timed_out:
            return {"ok": False, "error": f"ended at the time limit of {request.get('time_limit')}s", "log": log}
        found = parse_events(lines)
        if found["report"] is not None:
            return {"ok": True, "result": found["report"], "log": log}
        if found["error"]:
            return {"ok": False, "error": f"the model response failed: {found['error']}", "log": log}
        if proc.returncode:
            return {"ok": False, "error": f"Pi exited with code {proc.returncode}: {stderr_text[-500:]}", "log": log}
        return {"ok": False, "error": f"the run ended without calling {REPORT_TOOL}", "log": log}

    @staticmethod
    def _read(proc: subprocess.Popen[bytes], lines: list[bytes]) -> None:
        assert proc.stdout is not None
        buf = b""
        for chunk in iter(lambda: proc.stdout.read1(65536) if proc.stdout else b"", b""):  # type: ignore[union-attr]
            buf += chunk
            *complete, buf = buf.split(b"\n")
            lines.extend(complete)
        if buf:
            lines.append(buf)

    @staticmethod
    def _kill(proc: subprocess.Popen[bytes]) -> None:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()

    def cancel(self, run_id: str) -> None:
        with self._lock:
            self._cancelled.add(str(run_id))
            proc = self._procs.get(str(run_id))
        if proc is not None and proc.poll() is None:
            self._kill(proc)


def create(settings: dict[str, Any]) -> Pi:
    return Pi(settings)
