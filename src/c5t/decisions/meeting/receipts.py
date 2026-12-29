"""Decision receipts: one JSON line per event, append only, chained by sha256.

Same scheme as the memory piece and the gateway's call log: ``prev_sha256`` is the sha256
of the previous line's bytes, so editing, removing or reordering a line breaks the chain.
Lines hold ids and hashes (meeting, envelope, decision, requirement, ADR), never the
meeting's text.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from c5t.core import chain
from c5t.core.chain import GENESIS

__all__ = ["GENESIS", "KINDS", "SCHEMA", "ReceiptLog", "verify"]

SCHEMA = "c5t.decisions.receipt.v1"
KINDS = (
    "open",
    "envelope",
    "deadlock",
    "decision",
    "draft",
    "lock",
    "adr",
    "stage_open",
    "stage_lock",
    "stage_unlock",
    "stage_make_plan",
    "stage_approve_plan",
    "stage_execute",
    "stage_judge",
)


class ReceiptLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._last = chain.last_hash(path)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        if record.get("kind") not in KINDS:
            raise ValueError(f"receipt kind must be one of {KINDS}")
        line = chain.new_line(SCHEMA, self._last, record)
        self._last = chain.write_line(self.path, line)
        return line


def verify(path: Path) -> list[str]:
    """Problems found in a receipt log; an empty list means the chain holds."""
    return chain.verify(path, SCHEMA)
