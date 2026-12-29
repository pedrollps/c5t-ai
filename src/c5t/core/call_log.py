"""Appends call records to a chained JSON-lines log and checks that the chain still holds.

Each line carries `prev_sha256`, the sha256 of the line before (64 zeros for the first),
so editing, removing or reordering a line shows up in `verify`. A chain cannot catch a
change to the newest line by itself: the judge's receipt keeps `last_hash` to close that.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from . import chain
from .call_record import SCHEMA
from .chain import GENESIS, last_hash
from .lock import FileLock

__all__ = ["GENESIS", "CallLog", "last_hash", "read", "verify"]


class CallLog:
    """One append-only call log file, safe across threads and across processes.

    The gateway, the proxy and a bridge can share one run folder's calls.jsonl: each append
    holds a file lock while it reads the last hash and writes its line.
    """

    def __init__(self, path: Path, lock_timeout_s: float = 10.0) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._lock_timeout_s = lock_timeout_s

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._lock, FileLock(self.path, timeout_s=self._lock_timeout_s):
            line = chain.new_line(SCHEMA, last_hash(self.path), record)
            chain.write_line(self.path, line)
        return line


def read(path: Path) -> list[dict[str, Any]]:
    """Every record in the log, oldest first. Lines that are not JSON objects are skipped."""
    out: list[dict[str, Any]] = []
    with path.open("rb") as handle:
        for raw in handle:
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if isinstance(line, dict):
                out.append(line)
    return out


def verify(path: Path) -> list[str]:
    """Problems in the chain; an empty list means it holds."""
    return chain.verify(path, SCHEMA)
