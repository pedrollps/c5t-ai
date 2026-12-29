"""Compare files with the hashes locked for them (stand-in for Base B locks)."""

from __future__ import annotations

from typing import Any

from c5t.core.locked import LockState, check_lock, named

__all__ = ["LockState", "changed", "check_lock", "missing", "summarize"]


def summarize(states: list[LockState]) -> dict[str, Any]:
    return {s.name: s.to_dict() for s in states}


def changed(states: list[LockState]) -> list[str]:
    return named(states, "changed")


def missing(states: list[LockState]) -> list[str]:
    return named(states, "missing")
