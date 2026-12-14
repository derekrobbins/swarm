"""Harness: each worker is one non-interactive Pi process.

Facts about Pi this relies on (read from its documentation at 1.10.0): it has no Python
interface, so it runs as a subprocess in JSON mode; it does not signal a failed model
response through its exit code and has no limit on turns or time, so this module reads the
event stream and ends the process at the time limit; it assumes a large context window, so
the model's window and compaction settings are declared; project trust must be given
explicitly when non-interactive; it relies on the server's native tool calling; and it
refuses a provider without a key, so a model server that needs none is given a dummy one.
Each worker gets its own agent and session directories, so the operator's Pi setup is untouched.

A Sandbox may hide everything from a worker but its working copy, its scratch directory
and this module's own directory, which Swarm asks it to show read-only. So every file Pi
is pointed at is either written into scratch or, like the extension, part of this module.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

EXTENSION = Path(__file__).with_name("swarm-extension.js")
REPORT_TOOL = "swarm_report"
NO_KEY = "no-key"
LOG_TAIL = 60_000

TOOL_MAP = {
    "read_files": ["read", "grep", "find", "ls"],
    "edit_files": ["edit", "write"],
    "run_commands": ["powershell"] if sys.platform == "win32" else ["bash"],
}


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
        self._procs: dict[str, subprocess.Popen[bytes]] = {}
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()

    def _prepare(self, request: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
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

        tools = [REPORT_TOOL]
        for t in request.get("tools") or []:
            tools += TOOL_MAP.get(t, [])
        tools += [t["name"] for t in request.get("bridged_tools") or []]
        system = request["instructions"] + (
            f"\n\nWhen you have finished, call {REPORT_TOOL} once with your result as its arguments. "
            "Your work only counts once it is reported."
        )
        prompt = request["inputs"]
        if request.get("feedback"):
            prompt += "\n\n## Your previous result was rejected\n\n" + request["feedback"]
        args = [
            "--mode", "json", "-p",
            "--agent-dir", str(agent_dir), "--session-dir", str(session_dir),
            "--provider", "swarm", "--model", model["id"],
            "--no-extensions", "-e", str(EXTENSION),
            "--no-skills", "--no-prompt-templates", "--no-themes", "--no-mcp",
            "--no-approve", "--offline",
            "--tools", ",".join(dict.fromkeys(tools)),
            "--system-prompt", system,
        ]
        if model.get("thinking"):
            args += ["--thinking", str(model["thinking"])]
        cmd = [*request.get("command_prefix", []), *self.command, *self.extra_args, *args, "--", prompt]
        bridge = request.get("tool_bridge") or {}
        env = {
            **request.get("environment", {}),
            "PI_OFFLINE": "1",
            "SWARM_RESULT_SCHEMA": str(schema_file),
            "SWARM_TOOLS": str(tools_file),
            "SWARM_TOOL_BRIDGE": bridge.get("url", ""),
            "SWARM_TOOL_TOKEN": bridge.get("token", ""),
            "SWARM_MODEL_API_KEY": server.get("api_key") or "",
        }
        return cmd, env

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        run_id = str(request["run_id"])
        cmd, env = self._prepare(request)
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
