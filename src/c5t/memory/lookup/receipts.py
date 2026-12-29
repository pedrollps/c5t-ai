"""Memory receipts: one JSON line per lookup or write, append only, chained by sha256.

A lookup line says which layer answered, which item ids came back with their scores, the
cut-off in force and the coverage of the best hit, so a run can show where memory is
missing. Lines hold the question's sha256, never its text, and never item text.
``prev_sha256`` is the sha256 of the previous line's bytes; editing, removing or
reordering a line breaks the chain (same scheme as the gateway's call log).
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from .hashing import canonical, sha256_bytes

SCHEMA = "c5t.memory.receipt.v1"
GENESIS = "0" * 64
KINDS = ("lookup", "context", "write", "supersede", "promote", "stale")


class ReceiptLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._last = _last_hash(path)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        if record.get("kind") not in KINDS:
            raise ValueError(f"receipt kind must be one of {KINDS}")
        with self._lock:
            line = {
                "schema": SCHEMA,
                "id": uuid.uuid4().hex,
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "prev_sha256": self._last,
                **record,
            }
            data = canonical(line) + b"\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("ab") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            self._last = sha256_bytes(data)
        return line


def _with_newline(raw: bytes) -> bytes:
    return raw if raw.endswith(b"\n") else raw + b"\n"


def _last_hash(path: Path) -> str:
    if not path.exists():
        return GENESIS
    last = b""
    with path.open("rb") as handle:
        for raw in handle:
            if raw.strip():
                last = _with_newline(raw)
    return sha256_bytes(last) if last else GENESIS


def verify(path: Path) -> list[str]:
    """Problems found in a receipt log; an empty list means the chain holds."""
    problems: list[str] = []
    expected = GENESIS
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, start=1):
            problem = _check_line(raw, expected)
            if problem:
                problems.append(f"line {number}: {problem}")
            expected = sha256_bytes(_with_newline(raw))
    return problems


def _check_line(raw: bytes, expected: str) -> str:
    try:
        line = json.loads(raw)
    except ValueError:
        return "not JSON"
    record = cast(dict[str, Any], line) if isinstance(line, dict) else {}
    if record.get("schema") != SCHEMA:
        return f"schema is not {SCHEMA}"
    if record.get("prev_sha256") != expected:
        return "prev_sha256 does not match the line before (edited, removed or reordered)"
    if canonical(record) + b"\n" != _with_newline(raw):
        return "bytes are not canonical JSON (hand edited?)"
    return ""
