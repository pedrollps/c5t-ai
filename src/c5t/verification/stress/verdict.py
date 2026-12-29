"""The four verdict words and reading a verdict out of a tool's or judge's output."""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Any


class Status(StrEnum):
    """The four statuses c5t uses everywhere."""

    PASS = "PASS"  # noqa: S105 (a status word, not a password)
    FAIL = "FAIL"
    INDETERMINATE = "INDETERMINATE"
    SKIPPED = "SKIPPED"


def parse_status(stdout: str) -> tuple[Status | None, dict[str, Any] | None]:
    """Return the status and payload of the last JSON object on stdout that has a status.

    Anything else (no JSON, broken JSON, unknown word) gives (None, None): no verdict.
    """
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        word = payload.get("status") if isinstance(payload, dict) else None
        if word in Status.__members__:
            return Status(word), payload
    return _indented(stdout)


def _indented(stdout: str) -> tuple[Status | None, dict[str, Any] | None]:
    """An indented JSON object: the last block that starts with '{' at the start of a line."""
    lines = stdout.splitlines()
    for start in range(len(lines) - 1, -1, -1):
        if not lines[start].startswith("{"):
            continue
        try:
            payload = json.loads("\n".join(lines[start:]))
        except json.JSONDecodeError:
            continue
        word = payload.get("status") if isinstance(payload, dict) else None
        if word in Status.__members__:
            return Status(word), payload
    return None, None
