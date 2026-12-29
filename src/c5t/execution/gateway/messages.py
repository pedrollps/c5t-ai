"""Reading OpenAI-format chat messages: the last user text, the turn key, a plain prompt."""

from __future__ import annotations

import hashlib
import json
from typing import Any

CUT_MARK = "[earlier conversation cut]"
ROLE_LABELS = {"system": "System", "user": "User", "assistant": "Assistant", "tool": "Tool result"}


class BadMessages(ValueError):
    """The request's messages are not a list of role/content objects with a user turn."""


def check(messages: Any) -> list[dict[str, Any]]:
    if not isinstance(messages, list) or not messages:
        raise BadMessages("messages must be a non-empty list")
    for message in messages:
        if not isinstance(message, dict) or not isinstance(message.get("role"), str):
            raise BadMessages("each message needs a role")
    if not any(m["role"] == "user" for m in messages):
        raise BadMessages("messages need at least one user message")
    return messages


def text_of(message: dict[str, Any]) -> str:
    """Text content of one message; image and other parts are left out."""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p.get("text", "") for p in content if isinstance(p, dict)]
        return "\n".join(p for p in parts if isinstance(p, str) and p)
    return ""


def last_user_index(messages: list[dict[str, Any]]) -> int:
    for index in range(len(messages) - 1, -1, -1):
        if messages[index]["role"] == "user":
            return index
    raise BadMessages("messages need at least one user message")


def last_user_text(messages: list[dict[str, Any]]) -> str:
    return text_of(messages[last_user_index(messages)])


def turn_key(messages: list[dict[str, Any]]) -> str:
    """Same key for every call of one user turn (tool-call follow-ups add messages after)."""
    head = messages[: last_user_index(messages) + 1]
    canonical = json.dumps(head, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_prompt(messages: list[dict[str, Any]], max_chars: int) -> str:
    """One plain-text prompt for a headless CLI. Keeps the newest text when it must cut."""
    if len(messages) == 1:
        return _cut(text_of(messages[0]), max_chars)
    blocks = []
    for message in messages:
        text = text_of(message)
        if text:
            label = ROLE_LABELS.get(message["role"], message["role"])
            blocks.append(f"{label}:\n{text}")
    return _cut("\n\n".join(blocks), max_chars)


def _cut(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    keep = max(max_chars - len(CUT_MARK) - 2, 0)
    return f"{CUT_MARK}\n\n{text[len(text) - keep :]}"


def shorten_middle(text: str, max_chars: int) -> str:
    """Keep the start and the end of a long text (for the router's small window)."""
    if len(text) <= max_chars:
        return text
    head = (max_chars * 2) // 3
    tail = max(max_chars - head - 5, 0)
    return f"{text[:head]}\n...\n{text[len(text) - tail :]}" if tail else text[:max_chars]
