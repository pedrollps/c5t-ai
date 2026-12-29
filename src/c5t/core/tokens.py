"""Adds up tokens per agent, model, role or intent from one or more call logs.

Counts only what a call reported (proxy or the tool's own report). A call with no report is
counted in `calls_without_usage`, never as zero, so a total never looks more complete than it is.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from . import call_log
from .call_record import TOKEN_FIELDS

GROUPS = ("agent", "model", "role", "intent", "run")


def key(line: dict[str, Any], by: str) -> str:
    if by == "model":
        model = line.get("model") or {}
        return str(model.get("reported") or model.get("requested") or "(unknown)")
    field = {"intent": "intent_id", "run": "run_id"}.get(by, by)
    return str(line.get(field) or "(none)")


def totals(lines: Iterable[dict[str, Any]], by: str = "agent") -> dict[str, dict[str, int]]:
    if by not in GROUPS:
        raise ValueError(f"group by one of {GROUPS}")
    out: dict[str, dict[str, int]] = {}
    for line in lines:
        row = out.setdefault(key(line, by), _empty())
        row["calls"] += 1
        usage = line.get("usage") or {}
        if usage.get("source") in (None, "none"):
            row["calls_without_usage"] += 1
            continue
        for name in TOKEN_FIELDS:
            value = usage.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                row[name] += value
    return dict(sorted(out.items()))


def _empty() -> dict[str, int]:
    return {"calls": 0, "calls_without_usage": 0, **dict.fromkeys(TOKEN_FIELDS, 0)}


def from_files(paths: Iterable[Path], by: str = "agent") -> dict[str, dict[str, int]]:
    lines: list[dict[str, Any]] = []
    for path in paths:
        lines.extend(call_log.read(path))
    return totals(lines, by)
