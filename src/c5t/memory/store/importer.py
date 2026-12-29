"""Imports an old session history as UNVERIFIED dead ends, never as facts.

Input: JSON lines, one try each, with `error` (text), `diff` (text), and optionally `note`,
`commit`, `files`, `ts`, `source_id`. Each becomes a dead_end item with its error_fp and
diff_sha256, status UNVERIFIED, source "import", text scrubbed of secrets. Lines without an
error or a diff are skipped and counted. Importing the same file twice adds nothing new.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from c5t.core.hashing import sha256_text

from .fingerprint import diff_sha256, error_fp
from .items import ItemStatus, MemoryItem
from .scrubber import scrub
from .store import MemoryStore


@dataclass
class ImportReport:
    added: list[str] = field(default_factory=list)
    already: int = 0
    skipped: list[str] = field(default_factory=list)  # "line N: why"


def _item(row: dict[str, Any], origin: str, scope: str) -> MemoryItem:
    efp, dsha = error_fp(str(row["error"])), diff_sha256(str(row["diff"]))
    note = scrub(str(row.get("note") or row["error"]), None).text
    files = row.get("files") if isinstance(row.get("files"), list) else []
    return MemoryItem(
        id="IMP-" + sha256_text(f"{efp}|{dsha}")[:12],
        kind="dead_end",
        text=f"Old try failed: {note}"[:2000],
        scope=scope,
        status=ItemStatus.UNVERIFIED,
        source="import",
        commit=row.get("commit") if isinstance(row.get("commit"), str) else None,
        files=tuple(str(f) for f in files),
        error_fp=efp,
        diff=dsha,
        extra={"imported_from": origin, "ts": row.get("ts"), "source_id": row.get("source_id")},
    )


def import_history(store: MemoryStore, path: Path, scope: str = "") -> ImportReport:
    report = ImportReport()
    for number, raw in enumerate(path.read_text("utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            if not isinstance(row, dict) or not row.get("error") or not row.get("diff"):
                raise ValueError("needs error and diff")
            item = _item(row, path.name, scope)
        except ValueError as exc:
            report.skipped.append(f"line {number}: {exc}")
            continue
        if store.get(item.id) is not None:
            report.already += 1
            continue
        store.add(item, log=False)
        report.added.append(item.id)
    store.record({"kind": "import", "item_ids": report.added, "skipped": len(report.skipped)})
    return report
