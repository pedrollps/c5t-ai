"""Chained JSON-lines logs: each line carries the sha256 of the line before, so edits show up.

Shared by the call log and by the memory and decisions receipts. A line is canonical JSON with
`schema`, `id`, `ts` and `prev_sha256` (64 zeros for the first line). Editing, removing or
reordering a line breaks the chain; a change to the newest line alone needs an outside
`last_hash` (the judge's receipt keeps it).
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .hashing import canonical, sha256_bytes

GENESIS = "0" * 64
CHAIN_FIELDS = ("schema", "id", "ts", "prev_sha256")


def with_newline(raw: bytes) -> bytes:
    return raw if raw.endswith(b"\n") else raw + b"\n"


def new_line(schema: str, prev: str, record: dict[str, Any]) -> dict[str, Any]:
    """The chain fields first, then the record; the record may not set them itself."""
    clash = [name for name in CHAIN_FIELDS if name in record]
    if clash:
        raise ValueError(f"the log sets these fields itself: {clash}")
    stamp = datetime.now(UTC).isoformat(timespec="milliseconds")
    return {"schema": schema, "id": uuid.uuid4().hex, "ts": stamp, "prev_sha256": prev, **record}


def write_line(path: Path, line: dict[str, Any]) -> str:
    """Append one line durably; returns its sha256 (the next line's prev_sha256).

    A log cut off before its last newline gets one first, so two lines never run together.
    """
    data = canonical(line) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    lead = b"\n" if _missing_final_newline(path) else b""
    with path.open("ab") as handle:
        handle.write(lead + data)
        handle.flush()
        os.fsync(handle.fileno())
    return sha256_bytes(data)


def _missing_final_newline(path: Path) -> bool:
    if not path.exists() or path.stat().st_size == 0:
        return False
    with path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) != b"\n"


def last_hash(path: Path) -> str:
    """sha256 of the newest line, or GENESIS for a missing or empty log."""
    last = _last_line(path)
    return sha256_bytes(with_newline(last)) if last else GENESIS


def _last_line(path: Path, block: int = 4096) -> bytes:
    """The newest non-blank line, read backwards from the end so long logs stay fast."""
    if not path.exists():
        return b""
    with path.open("rb") as handle:
        end = handle.seek(0, os.SEEK_END)
        tail = b""
        while end > 0:
            start = max(0, end - block)
            handle.seek(start)
            tail = handle.read(end - start) + tail
            end = start
            lines = [ln for ln in tail.split(b"\n") if ln.strip()]
            if len(lines) > 1 or (lines and end == 0):
                return lines[-1]
    return b""


def verify(path: Path, schema: str) -> list[str]:
    """Problems in the chain; an empty list means it holds."""
    problems: list[str] = []
    expected = GENESIS
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, start=1):
            problem = check_line(raw, expected, schema)
            if problem:
                problems.append(f"line {number}: {problem}")
            expected = sha256_bytes(with_newline(raw))
    return problems


def check_line(raw: bytes, expected: str, schema: str) -> str:
    try:
        line = json.loads(raw)
    except ValueError:
        return "not JSON"
    if not isinstance(line, dict) or line.get("schema") != schema:
        return f"schema is not {schema}"
    if line.get("prev_sha256") != expected:
        return "prev_sha256 does not match the line before (edited, removed or reordered)"
    if canonical(line) + b"\n" != with_newline(raw):
        return "bytes are not canonical JSON (hand edited?)"
    return ""
