"""Reads `agy --output-format stream-json` (or json) output: answer, status, usage, tool use.

Event names from the official headless docs: init (model, permission_mode), step_update
(conversation_id, step_type, tool_name, tool_info), result (status, response, error, usage,
conversation_id). A single `--output-format json` envelope is read as a result too.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..contract import Parsed, Usage

SOFT_DENY = re.compile(r"\b(denied|not allowed|requires approval|permission)\b", re.IGNORECASE)


def parse(events_path: Path, stderr_text: str) -> Parsed:
    state: dict[str, Any] = {"model": None, "session": None, "result": None, "tool_errors": 0}
    actions: Counter[str] = Counter()
    count = 0
    for event in _events(events_path):
        count += 1
        _apply(event, state, actions)
    result = state["result"] or {}
    denied = sum(1 for line in stderr_text.splitlines() if SOFT_DENY.search(line))
    return Parsed(
        answer=str(result.get("response") or "").strip(),
        session_id=result.get("conversation_id") or state["session"],
        model_reported=state["model"],
        usage=_usage(result.get("usage") or {}),
        tool_status=result.get("status"),
        error=str(result.get("error") or ""),
        denied_tools=max(denied, state["tool_errors"]),
        actions=dict(actions),
        events_read=count,
    )


def _apply(event: dict[str, Any], state: dict[str, Any], actions: Counter[str]) -> None:
    kind = event.get("event")
    if kind == "init":
        state["model"] = event.get("model") or state["model"]
    elif kind == "step_update":
        _on_step(event, state, actions)
    elif kind == "result" or (kind is None and "status" in event and "response" in event):
        state["result"] = event


def _on_step(event: dict[str, Any], state: dict[str, Any], actions: Counter[str]) -> None:
    state["session"] = event.get("conversation_id") or state["session"]
    if event.get("step_type") != "tool" or event.get("state") != "DONE":
        return
    actions[str(event.get("tool_name") or "tool")] += 1
    info = event.get("tool_info") or {}
    if isinstance(info, dict) and info.get("error"):
        state["tool_errors"] += 1


def _events(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _usage(raw: dict[str, Any]) -> Usage:
    def num(key: str) -> int | None:
        value = raw.get(key)
        return value if isinstance(value, int) else None

    return Usage(
        num("input_tokens"), num("cache_read_tokens"), num("output_tokens"), num("thinking_tokens")
    )
