"""Memory receipts: one JSON line per lookup or write, append only, chained by sha256.

A lookup line says which layer answered, which item ids came back with their scores, the
cut-off in force and the coverage of the best hit, so a run can show where memory is
missing. Lines hold the question's sha256, never its text, and never item text.
``prev_sha256`` is the sha256 of the previous line's bytes; editing, removing or
reordering a line breaks the chain (same scheme as the gateway's call log).
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from c5t.core import chain
from c5t.core.chain import GENESIS

__all__ = ["GENESIS", "KINDS", "SCHEMA", "ReceiptLog", "verify"]

SCHEMA = "c5t.memory.receipt.v1"
KINDS = (
    "lookup",
    "context",
    "write",
    "supersede",
    "promote",
    "stale",
    "attempt",
    "breaker",
    "handoff",
    "import",
    "recheck",
    "assemble",
)


class ReceiptLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._last = chain.last_hash(path)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        if record.get("kind") not in KINDS:
            raise ValueError(f"receipt kind must be one of {KINDS}")
        with self._lock:
            line = chain.new_line(SCHEMA, self._last, record)
            self._last = chain.write_line(self.path, line)
        return line


def verify(path: Path) -> list[str]:
    """Problems found in a receipt log; an empty list means the chain holds."""
    return chain.verify(path, SCHEMA)
