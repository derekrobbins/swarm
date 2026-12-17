"""Drives Swarm through its commands, with scripted fake modules, and reads the operator's views."""

from __future__ import annotations

import http.client
import importlib.metadata
import io
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
from urllib.parse import urlsplit
import yaml

from swarm.app import Swarm
from swarm.cli import main
from swarm.config import deep_merge
from swarm.init import Included
from swarm.testing.script import Script
from swarm.web import WebServer

FAKES_DIR = Path(__file__).resolve().parents[1] / "src" / "swarm" / "testing" / "modules"
# A tiny stand-in for the web UI's static export, so the tests need no npm build.
WEB_EXPORT = Path(__file__).resolve().parent / "web_export"

# The default set, and the configuration it includes. Swarm's code never names it; the tests may.
DEFAULT_SET = Path(str(resources.files("swarm_defaults")))
INCLUDED = Included(config=DEFAULT_SET / "config", name="swarm-defaults",
                    version=importlib.metadata.version("swarm-defaults"))

# An editor that opens nothing, for `swarm init`.
NO_EDITOR = shlex.join([sys.executable, "-c", "pass"])


def included_configuration() -> dict[str, Any]:
    """The included config.yaml, as written."""
    return yaml.safe_load((INCLUDED.config / "config.yaml").read_text(encoding="utf-8"))


def included_machine() -> dict[str, Any]:
    """The included state machine, machine.yaml, as written."""
    return yaml.safe_load((INCLUDED.config / "machine.yaml").read_text(encoding="utf-8"))


def verify_file_exists(name: str) -> str:
    """A cross-platform verification command that passes when a file exists."""
    code = f"import pathlib,sys; sys.exit(0 if pathlib.Path({name!r}).exists() else 1)"
    return f'"{sys.executable}" -c "{code}"'


LEAF = {
    "classify": [{"result": {"kind": "feature", "impact": 3, "title": "Add a greeting"}}],
    "expand": [{"result": {"description": "Write hello.txt.", "research_requests": []}}],
    "grill-arch": [{"result": {"questions": []}}],
    "grill": [{"result": {"questions": []}}],
    "record": [{"result": {"drafts": []}}],
    "spec": [{"result": {"spec": "Create hello.txt containing hi.", "small_enough": True, "size_reason": "one file"}}],
    "code": [{"result": {"summary": "added hello.txt"}, "files": {"hello.txt": "hi\n"}}],
    "review": [{"result": {"review_passed": True, "review_notes": "fine"}}],
}


def question(text: str, options: list[str], recommended: int = 0) -> dict[str, Any]:
    return {"question": text, "options": options, "recommended": recommended, "tradeoffs": "some"}


def poke_machine(poke: dict, commands: dict | None = None) -> dict:
    """A project machine with a `poke` command and state; `poke` gives the state's own keys."""
    return {
        "facts": {"flag": {"type": "text"}, "link": {"type": "text"}},
        "commands": {"poke": {"help": "poke", "create": {"state": "poke"}}, **(commands or {})},
        "states": {"poke": {"next": ["poked"], "requires": [{"no_fact": "flag"}], **poke},
                   "poked": {"requires": [{"has_fact": "flag"}]}},
    }


# A state that records a link, then waits for the operator outside Swarm.
WAITS = {"steps": [{"action": "set_facts", "with": {"link": "http://x/1"}}, {"action": "wait"}],
         "attention": {"text": "press the button", "shows": ["link"]}}


class Driver:
    def __init__(self, tmp_path: Path, monkeypatch: Any):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        monkeypatch.setenv("SWARM_HOME", str(self.home))
        self.script = Script(tmp_path / "script")
        self.script.write({})
        self.hosting_state = tmp_path / "hosting.json"
        self.mirror_state = tmp_path / "mirror.json"
        # The central configuration is the included one, copied by `swarm init`, with these
        # settings over it. Its platform settings are left out so every platform runs the
        # same machine.
        monkeypatch.setenv("VISUAL", NO_EDITOR)
        self.cli("init")
        copied = (self.home / "config" / "config.yaml").read_text(encoding="utf-8")
        self.header = copied.splitlines()[0]
        included = yaml.safe_load(copied)
        included.pop("platforms", None)
        self.machine: dict[str, Any] = yaml.safe_load((self.home / "config" / "machine.yaml").read_text(encoding="utf-8"))
        self.machine.pop("platforms", None)
        self.central: dict[str, Any] = deep_merge(included, {
            "projects_dir": str(tmp_path / "projects"),
            "model_servers": {"gpu": {"url": "http://model.invalid/v1", "slots": 1}},
            "models": {"m": {"id": "fake-model", "servers": ["gpu"], "context_window": 8192}},
            "default_model": "m",
            "module_sources": ["package:swarm_defaults/modules", str(FAKES_DIR)],
            "profiles": {
                "fake-harness": {"default": {"script": str(self.script.dir)}},
                "fake-web-search": {"default": {"pages": {}}},
                "fake-code-hosting": {"default": {"state": str(self.hosting_state)}},
                "fake-mirror": {"default": {"state": str(self.mirror_state)}},
            },
            "modules": {
                "version_control": {"module": "git"},
                "harness": {"module": "fake-harness"},
                "web_search": {"module": "fake-web-search"},
                "sandbox": None,
            },
            "limits": {"poll_interval": 0, "time_limit_grace": 0.2, "worker_retries": 1, "validation_retries": 1},
        })
        self.write_central()

    # Configuration

    def write_central(self, **overrides: Any) -> None:
        self.central = deep_merge(self.central, overrides)
        path = self.home / "config" / "config.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.header + "\n" + yaml.safe_dump(self.central, sort_keys=False), encoding="utf-8")

    def write_machine(self, **overrides: Any) -> None:
        self.machine = deep_merge(self.machine, overrides)
        path = self.home / "config" / "machine.yaml"
        path.write_text(yaml.safe_dump(self.machine, sort_keys=False), encoding="utf-8")

    def project_folder(self, name: str = "app") -> Path:
        return self.tmp / "projects" / name

    def write_project_config(self, config: dict[str, Any], name: str = "app") -> None:
        path = self.project_folder(name) / ".swarm" / "config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")

    def write_project_machine(self, machine: dict[str, Any], name: str = "app") -> None:
        path = self.project_folder(name) / ".swarm" / "machine.yaml"
        path.write_text(yaml.safe_dump(machine), encoding="utf-8")

    def write_skill(self, where: Path, name: str, text: str) -> None:
        where.mkdir(parents=True, exist_ok=True)
        (where / f"{name}.md").write_text(text, encoding="utf-8")

    # Commands

    def cli(self, *args: str, expect: int = 0) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args), included=INCLUDED)
        assert code == expect, f"swarm {' '.join(args)} exited {code}: {err.getvalue()}{out.getvalue()}"
        return out.getvalue() + err.getvalue()

    def new(self, name: str = "app", verification: str | None = verify_file_exists("hello.txt"), **config: Any) -> Path:
        self.cli("new", name)
        if verification is not None or config:
            cfg = dict(config)
            if verification is not None:
                cfg["verification"] = verification
            self.write_project_config(cfg, name)
        return self.project_folder(name)

    def propose(self, text: str = "say hello", project: str = "app") -> int:
        out = self.cli("propose", project, text)
        return int(out.split("#")[1].split()[0])

    def poke(self, text: str = "something", project: str = "app") -> int:
        return int(self.cli("poke", project, text).split("#")[1].split()[0])

    def research(self, text: str, project: str = "app") -> int:
        out = self.cli("research", project, text)
        return int(out.split("#")[1].split()[0])

    def waiting_question(self, text: str = "Which <b>format</b>?") -> tuple[int, int]:
        """A top-level item and its question, which waits for the operator."""
        self.script.write({**LEAF, "grill-arch": [{"result": {"questions": [question(text, ["plain text", "json"])]}},
                                                  {"result": {"questions": []}}]})
        self.script.add("consequential", {"result": {"consequential": True, "consequential_reason": "because"}})
        item = self.propose()
        self.run()
        (q,) = [i["number"] for i in self.items() if i["kind"] == "question"]
        return item, q

    def occupy_first_ids(self, items: int = 2) -> None:
        """Register a project `other` holding `items` rejected items, so the items of projects
        made later have ids unlike their item numbers."""
        self.cli("new", "other")
        for _ in range(items):
            self.cli("reject", self.ref(self.propose("occupied", project="other"), "other"))

    def run(self) -> None:
        self.cli("run", "--until-idle")

    @staticmethod
    def ref(number: int, project: str = "app") -> str:
        """How the operator names item `number` of `project`."""
        return f"{project}#{number}"

    def answer(self, number: int, option: int | None = None, text: str | None = None, project: str = "app") -> str:
        if option is not None:
            return self.cli("answer", self.ref(number, project), "--option", str(option))
        assert text is not None
        return self.cli("answer", self.ref(number, project), "--text", text)

    # Views

    def status(self, project: str | None = None) -> list[dict[str, Any]]:
        args = ["status", "--json"] + ([project] if project else [])
        return json.loads(self.cli(*args))

    def item(self, number: int, project: str = "app") -> dict[str, Any]:
        for i in self.items(project):
            if i["number"] == number:
                return i
        raise KeyError(number)

    def items(self, project: str = "app") -> list[dict[str, Any]]:
        return self.status(project)[0]["items"]

    def history(self, number: int, project: str = "app") -> dict[str, Any]:
        return json.loads(self.cli("history", self.ref(number, project), "--json"))

    def path(self, number: int, project: str = "app") -> list[str]:
        """The states the item has entered, in order."""
        return [e["to"] for e in self.history(number, project)["events"] if e["type"] == "transition"]

    def runs(self, number: int, skill: str | None = None, project: str = "app") -> list[dict[str, Any]]:
        return [e for e in self.history(number, project)["events"] if e["type"] == "run" and (skill is None or e["skill"] == skill)]

    # Version control, as the operator would use it

    def git(self, *args: str, project: str = "app") -> str:
        return subprocess.run(
            ["git", *args], cwd=self.project_folder(project), check=True, capture_output=True, text=True,
            env={**os.environ, "GIT_AUTHOR_NAME": "Op", "GIT_AUTHOR_EMAIL": "op@x", "GIT_COMMITTER_NAME": "Op",
                 "GIT_COMMITTER_EMAIL": "op@x"},
        ).stdout

    def operator_merges(self, item_id: int, project: str = "app") -> None:
        self.git("merge", "--no-ff", "-m", "merge", f"swarm/{item_id}", project=project)

    # The web UI, as the operator's browser would use it

    @contextmanager
    def web(self, token: str | None = None, host: str = "127.0.0.1", static_root: Path = WEB_EXPORT) -> Iterator[WebClient]:
        """A web UI on the loopback address, or on `host`, over a Swarm of its own, serving a tiny
        fixture export unless given another. The client reaches a wildcard host through the
        loopback address."""
        swarm = Swarm()
        server = WebServer(swarm, host, 0, token, static_root)
        try:
            server.start()
            url = f"http://127.0.0.1:{server.port}" if host == "0.0.0.0" else server.url
            with WebClient(url) as client:
                yield client
        finally:
            server.close()
            swarm.close()


class WebClient:
    """The operator's browser: keeps the session cookie and sends JSON from the UI's own origin."""

    def __init__(self, url: str):
        self.url = url
        self.last_set_cookie = ""
        self._client = httpx.Client(base_url=url)

    def __enter__(self) -> WebClient:
        return self

    def __exit__(self, *exc: Any) -> None:
        self._client.close()

    def api(self, path: str, **headers: str) -> tuple[int, Any]:
        """The status and parsed JSON body of a GET."""
        response = self._client.get(path, headers=headers)
        return response.status_code, response.json()

    def send(self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> tuple[int, Any]:
        """The status and body of a JSON POST, as the UI's own pages send it; the body parsed if it is JSON."""
        response = self._client.post(path, content=json.dumps(body).encode("utf-8"),
                                     headers={"Origin": self.url, "Content-Type": "application/json", **(headers or {})})
        cookies = response.headers.get_list("set-cookie")
        if cookies:
            self.last_set_cookie = cookies[-1]
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.status_code, response.json()
        return response.status_code, response.text

    def sent(self, target: str) -> tuple[int, str]:
        """The status and body for a request line sent exactly as written, which an HTTP client would tidy."""
        parts = urlsplit(self.url)
        connection = http.client.HTTPConnection(parts.hostname or "127.0.0.1", parts.port)
        try:
            connection.putrequest("GET", target, skip_host=True)
            connection.putheader("Host", parts.netloc)
            connection.endheaders()
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", errors="replace")
        finally:
            connection.close()

    def raw(self, path: str, **headers: str) -> httpx.Response:
        return self._client.get(path, headers=headers)

    def head(self, path: str, **headers: str) -> httpx.Response:
        return self._client.head(path, headers=headers)
