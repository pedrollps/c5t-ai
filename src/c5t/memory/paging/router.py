"""Where a turn goes, and what to page in for it: code shortcuts first, then one tev1 call.

Obvious turns never reach a model: an explicit page address, a slash command, a short
greeting, a file path or a units check is routed by rules. Anything else costs one tev1 call
that returns both answers at once, {"route", "page_in_queries"}, under a JSON schema that
llama.cpp enforces, so the router and the pager don't add two model passes before the main
model starts. tev1 only chooses: it writes queries, never summaries or notes.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol

from .addresses import LABEL_RX

ROUTES = ("chat", "memory", "check", "code", "command")
SCHEMA = {
    "type": "object",
    "properties": {
        "route": {"enum": list(ROUTES)},
        "page_in_queries": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["route", "page_in_queries"],
    "additionalProperties": False,
}
_ADDRESS = re.compile(LABEL_RX.pattern.strip("^$"))
_GREETING = {
    "oi",
    "ok",
    "okay",
    "obrigado",
    "valeu",
    "thanks",
    "thank",
    "you",
    "hi",
    "hello",
    "bom",
    "dia",
    "boa",
    "noite",
    "tarde",
    "beleza",
    "blz",
    "tchau",
    "bye",
}
_PATH = re.compile(r"[\w./\\-]+\.(py|mo|lean|toml|json|md|txt|rs|ps1|sh|csv|inp|dat)\b")
_UNITS = re.compile(r"\d\s*(V|A|W|Ω|ohm|N|Nm|N·m|rpm|Hz|kg|m/s|°C|K|J|Pa|bar)\b")


@dataclass(frozen=True)
class Route:
    route: str
    page_in_queries: list[str]
    addresses: list[int] = field(default_factory=list)
    by: str = "rule"  # rule, or the model's name

    def to_dict(self) -> dict:
        return {
            "route": self.route,
            "page_in_queries": self.page_in_queries,
            "addresses": self.addresses,
            "by": self.by,
        }


class Model(Protocol):
    name: str

    def route(self, turn: str) -> Route: ...


def shortcut(turn: str) -> Route | None:
    """The rule-only route, or None when a model has to decide."""
    text = turn.strip()
    addresses = [int(m.group(1)) for m in _ADDRESS.finditer(text)]
    if addresses:
        return Route("memory", [], addresses)
    if text.startswith("/"):
        return Route("command", [])
    words = re.findall(r"\w+", text.lower())
    if words and len(words) <= 3 and set(words) <= _GREETING:
        return Route("chat", [])
    if _UNITS.search(text) and "=" in text:
        return Route("check", [text])
    if _PATH.search(text):
        return Route("code", [text])
    return None


class StandIn:
    """No model: every turn that rules can't route goes to memory with the turn as its query."""

    name = "stand-in"

    def route(self, turn: str) -> Route:
        return Route("memory", [turn], by=self.name)


class Tev:
    """tev1 through llama.cpp's server, one call, output held to SCHEMA."""

    def __init__(self, base_url: str, model: str, timeout: float = 30.0) -> None:
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout
        self.name = f"tev:{model}"

    def route(self, turn: str) -> Route:
        body = json.dumps(
            {
                "model": self.model,
                "temperature": 0,
                "messages": [
                    {
                        "role": "system",
                        "content": "Route the turn (chat, memory, check, code, "
                        "command) and write up to 3 short search queries for the notes it needs. "
                        "Write nothing else.",
                    },
                    {"role": "user", "content": turn},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "route", "schema": SCHEMA},
                },
            }
        )
        request = urllib.request.Request(  # noqa: S310 (a configured loopback server)
            f"{self.base_url}/v1/chat/completions",
            body.encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as answer:  # noqa: S310
            out = json.loads(json.loads(answer.read())["choices"][0]["message"]["content"])
        route = out["route"] if out.get("route") in ROUTES else "memory"
        queries = [q for q in out.get("page_in_queries", []) if isinstance(q, str)][:3]
        return Route(route, queries, by=self.name)


def route(turn: str, model: Model) -> Route:
    return shortcut(turn) or model.route(turn)
