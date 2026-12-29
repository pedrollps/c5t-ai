"""Reads a worker's `pi --mode json` output: the final answer, the model and the token counts.

Chosen in the config (`output = "pi-json"` on an adapter), so the gateway's code still runs any
CLI. Pi writes one JSON object per line; every assistant `message_end` carries that response's
own usage, so a turn's tokens are the sum over its responses (source cli: Pi's own report).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from c5t.core import call_record

FIELDS = {
    "input_tokens": "input",
    "cached_input_tokens": "cacheRead",
    "output_tokens": "output",
    "reasoning_tokens": "reasoning",
}
FAILED_STOPS = ("error", "aborted")


@dataclass
class PiRun:
    answer: str = ""
    model: str | None = None
    error: str = ""
    usage: dict[str, Any] = field(default_factory=call_record.usage)
    events: int = 0


def read(stdout: str) -> PiRun:
    run = PiRun()
    totals: dict[str, int] = {}
    last: dict[str, Any] | None = None
    for line in stdout.split("\n"):
        event = _event(line)
        if event is None:
            continue
        run.events += 1
        message = event.get("message")
        if event.get("type") != "message_end" or not isinstance(message, dict):
            continue
        if message.get("role") == "assistant":
            last = message
            _add(totals, message.get("usage"))
    if last is not None:
        _finish(run, last)
    if totals:
        run.usage = call_record.usage("cli", **totals)
    return run


def _event(line: str) -> dict[str, Any] | None:
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def _add(totals: dict[str, int], usage: Any) -> None:
    if not isinstance(usage, dict):
        return
    for ours, theirs in FIELDS.items():
        value = usage.get(theirs)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            totals[ours] = totals.get(ours, 0) + value


def _finish(run: PiRun, message: dict[str, Any]) -> None:
    content = message.get("content")
    blocks = content if isinstance(content, list) else []
    run.answer = "".join(
        str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
    ).strip()
    provider, model = message.get("provider"), message.get("model")
    run.model = f"{provider}/{model}" if provider and model else (model or None)
    if message.get("stopReason") in FAILED_STOPS:
        run.error = str(message.get("errorMessage") or message.get("stopReason"))
