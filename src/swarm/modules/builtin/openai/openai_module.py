"""Model: one call to an OpenAI-compatible chat completions endpoint.

The result schema is always sent as a JSON-schema response format. Servers differ in
whether they enforce it, so this module only parses the reply as JSON; Swarm validates it.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx


class OpenAICompatible:
    def __init__(self, settings: dict[str, Any]):
        self.thinking_parameter = settings.get("thinking_parameter")
        self.extra_body = dict(settings.get("extra_body") or {})

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        server, model = request["server"], request["model"]
        messages = [
            {"role": "system", "content": request["instructions"] + "\n\nReply with one JSON object that matches the schema, and nothing else."},
            {"role": "user", "content": request["inputs"]},
        ]
        if request.get("feedback"):
            messages.append({"role": "user", "content": request["feedback"]})
        body: dict[str, Any] = {
            **self.extra_body,
            "model": model["id"],
            "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {"name": "result", "schema": request["schema"]}},
        }
        if self.thinking_parameter and model.get("thinking"):
            body[self.thinking_parameter] = model["thinking"]
        headers = {"Authorization": f"Bearer {server['api_key']}"} if server.get("api_key") else {}
        url = server["url"].rstrip("/") + "/chat/completions"
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=float(request.get("time_limit") or 600))
        except httpx.HTTPError as e:
            return {"ok": False, "error": f"could not reach the model server: {e}", "log": ""}
        if resp.status_code != 200:
            return {"ok": False, "error": f"model server returned {resp.status_code}: {resp.text[:500]}", "log": resp.text[:5000]}
        try:
            content = resp.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            return {"ok": False, "error": "the model server's reply had no message content", "log": resp.text[:5000]}
        text = _strip_fences(content)
        try:
            result = json.loads(text)
        except json.JSONDecodeError as e:
            return {"ok": False, "error": f"the reply was not JSON: {e}", "log": content[:5000]}
        return {"ok": True, "result": result, "log": content[:5000]}


def _strip_fences(text: str) -> str:
    m = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.S)
    return m.group(1) if m else text.strip()


def create(settings: dict[str, Any]) -> OpenAICompatible:
    return OpenAICompatible(settings)
