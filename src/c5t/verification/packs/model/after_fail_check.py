"""Wrap a model check with the after-a-FAIL rule: history, old-value rerun, extrapolated mark."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from c5t.core.lock import FileLock
from c5t.verification.packs.model import after_fail as af
from c5t.verification.packs.model.result import CheckResult, Status


def _last(history: Path, ident: str) -> dict[str, Any] | None:
    if not history.is_file():
        return None
    last = None
    for line in history.read_text("utf-8").splitlines():
        rec = json.loads(line)
        if rec.get("identity") == ident:
            last = rec
    return last


def _append(history: Path, rec: dict[str, Any]) -> None:
    """One line, under a lock: the judge runs checks side by side and two may finish at once."""
    history.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(history), history.open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(rec, sort_keys=True) + "\n")


def _review(check, data, result: CheckResult, prev: dict[str, Any], now: dict) -> CheckResult:
    diffs = af.changed(prev["snapshot"], now)
    if not diffs:
        return result
    unsourced = [d["param"] for d in diffs if not af.justified(data, d["param"])]
    with tempfile.TemporaryDirectory() as tmp:
        old = check(af.old_request(data, diffs, Path(tmp)))
    note = {
        "changed_since_fail": diffs,
        "unsourced": unsourced,
        "old_values": {"status": str(old.status), "value": old.value, "reason": old.reason},
        "mark": "extrapolated" if unsourced else "checked",
    }
    evidence = {**result.evidence, "after_fail": note}
    status, reason = result.status, result.reason
    if unsourced and result.status == Status.PASS and old.status != Status.PASS:
        status = Status.INDETERMINATE
        reason = (
            f"passes only after {', '.join(unsourced)} changed following a FAIL, with no source "
            f"or data for the change (old values: {old.status}): extrapolated, not checked"
        )
    return CheckResult(result.value, result.unit, status, evidence, reason)


def guarded(check_id: str, check):
    """``check`` with the rule applied when C5T_JUDGE_HISTORY names a history file."""

    def run(data: Mapping[str, Any], ctx=None) -> CheckResult:
        result = check(data, ctx) if ctx is not None else check(data)
        path = os.environ.get(af.HISTORY_ENV)
        if not path:
            return result
        history, ident = Path(path), af.identity(check_id, data)
        now = af.snapshot(data)
        prev = _last(history, ident)
        if prev and prev.get("status") == "FAIL":
            result = _review(lambda d: check(d, ctx) if ctx else check(d), data, result, prev, now)
        _append(history, {"identity": ident, "status": str(result.status), "snapshot": now})
        return result

    return run
