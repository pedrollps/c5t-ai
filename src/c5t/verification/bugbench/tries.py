"""Remembers the diffs that already failed for each bug, so the same diff sent again is blocked.

One JSON line per failed try in `<state>/tries.jsonl`. When this moves into c5t, the worker
loop uses memory's attempts table (`c5t-session check/record`) instead and this file goes.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from c5t.core.lock import FileLock


def _path(state: Path) -> Path:
    return state / "tries.jsonl"


def failed_before(state: Path | None, bug: str, diff_sha256: str) -> bool:
    if state is None or not _path(state).is_file():
        return False
    for line in _path(state).read_text("utf-8").splitlines():
        row = json.loads(line)
        if row["bug"] == bug and row["diff_sha256"] == diff_sha256:
            return True
    return False


def record_failure(
    state: Path | None, bug: str, diff_sha256: str, author: str, reason: str
) -> None:
    if state is None:
        return
    state.mkdir(parents=True, exist_ok=True)
    row = {
        "bug": bug,
        "diff_sha256": diff_sha256,
        "author": author,
        "reason": reason,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with FileLock(_path(state)), _path(state).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
