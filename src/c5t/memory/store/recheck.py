"""Re-runs STALE items with the command from their receipt: still holds, fixed, or not confirmed.

An item carries the check that sealed it in `extra["check"]` = {"argv": [...], "expect_exit":
N}. For a fact (decision, parameter, equation) the check passing again means "still holds";
for a dead end, a check that still fails means "still holds" and one that passes means
"fixed". A missing command, a timeout or any other result is "not confirmed". The re-checker
only reports: re-sealing an item stays with the judge or the owner.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .items import ItemStatus, MemoryItem
from .store import MemoryStore

TIMEOUT_S = 600
VERDICTS = ("still_holds", "fixed", "not_confirmed")


@dataclass(frozen=True)
class Recheck:
    item_id: str
    verdict: str
    detail: str


def _run(check: dict[str, Any], root: Path) -> int | None:
    argv = check.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return None
    try:
        done = subprocess.run(  # noqa: S603 - argv from the item's receipt, no shell
            argv,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode


def recheck_item(item: MemoryItem, root: Path) -> Recheck:
    check = item.extra.get("check")
    if not isinstance(check, dict):
        return Recheck(item.id, "not_confirmed", "no check command in the item's receipt")
    expect = check.get("expect_exit", 0)
    code = _run(check, root)
    if code is None:
        return Recheck(item.id, "not_confirmed", "the check did not run")
    passed = code == expect
    if item.kind == "dead_end":
        return Recheck(item.id, "fixed" if passed else "still_holds", f"exit {code}")
    return Recheck(item.id, "still_holds" if passed else "not_confirmed", f"exit {code}")


def recheck_stale(store: MemoryStore, root: Path) -> list[Recheck]:
    out = [recheck_item(it, root) for it in store.items() if it.status is ItemStatus.STALE]
    store.record(
        {
            "kind": "recheck",
            "item_ids": [r.item_id for r in out],
            "verdicts": [r.verdict for r in out],
        }
    )
    return out
