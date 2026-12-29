"""Reads `codex exec --json` output: session id, final answer, token use, errors, action counts.

Event names from the official docs: thread.started, turn.started, turn.completed (usage),
turn.failed, error, item.started / item.updated / item.completed. Lines that are not JSON
are skipped and counted, never fatal.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..contract import Parsed, Usage


def parse(events_path: Path, last_message_path: Path) -> Parsed:
    state: dict[str, Any] = {
        "session": None,
        "model": None,
        "usage": Usage(),
        "error": "",
        "text": "",
        "completed": False,
    }
    actions: Counter[str] = Counter()
    count = 0
    for event in _events(events_path):
        count += 1
        _apply(event, state, actions)
    answer = _read(last_message_path) or state["text"]
    tool_status = "completed" if state["completed"] else ("failed" if state["error"] else None)
    parsed = Parsed(
        answer=answer.strip(),
        session_id=state["session"],
        model_reported=state["model"],
        usage=state["usage"],
        tool_status=tool_status,
        error=state["error"],
        actions=dict(actions),
        events_read=count,
    )
    return parsed


def _apply(event: dict[str, Any], state: dict[str, Any], actions: Counter[str]) -> None:
    state["model"] = _model_in(event) or state["model"]
    kind = str(event.get("type"))
    handler = _HANDLERS.get("error" if kind == "turn.failed" else kind)
    if handler is not None:
        handler(event, state, actions)


def _on_thread(event: dict[str, Any], state: dict[str, Any], _: Counter[str]) -> None:
    state["session"] = event.get("thread_id") or state["session"]


def _on_turn_done(event: dict[str, Any], state: dict[str, Any], _: Counter[str]) -> None:
    state["completed"] = True
    state["usage"] = _usage(event.get("usage") or {})


def _on_error(event: dict[str, Any], state: dict[str, Any], _: Counter[str]) -> None:
    state["error"] = _error_text(event) or state["error"] or str(event.get("type"))


def _on_item(event: dict[str, Any], state: dict[str, Any], actions: Counter[str]) -> None:
    item = event.get("item") or {}
    item_type = str(item.get("type", "unknown"))
    actions[item_type] += 1
    if item_type == "agent_message" and isinstance(item.get("text"), str):
        state["text"] = item["text"]


_HANDLERS = {
    "thread.started": _on_thread,
    "turn.completed": _on_turn_done,
    "error": _on_error,
    "item.completed": _on_item,
}


def _events(path: Path) -> list[dict[str, Any]]:
    out = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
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
        num("input_tokens"),
        num("cached_input_tokens"),
        num("output_tokens"),
        num("reasoning_output_tokens"),
    )


def _error_text(event: dict[str, Any]) -> str:
    err = event.get("error")
    if isinstance(err, dict):
        return str(err.get("message", ""))
    return str(event.get("message") or err or "")


def _model_in(event: dict[str, Any]) -> str | None:
    for holder in (event, event.get("item") or {}, event.get("turn") or {}):
        if isinstance(holder, dict) and isinstance(holder.get("model"), str):
            return holder["model"]
    return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
