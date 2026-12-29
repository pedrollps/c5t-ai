"""Records every try at an intent, blocks a repeat of a known-bad diff, and trips the brake at 3.

Before a run: the same diff that already failed for this intent, or that matches a VERIFIED
dead end (error_fp + diff), is blocked with the reason and the item it cites; one that only
matches an UNVERIFIED (imported) dead end runs, with a warning. After 3 failed tries the
intent's brake is on: nothing more runs until the owner resets it, and the reset says who did it.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .items import ItemStatus
from .store import MemoryStore, dead_key

BRAKE_AT = 3
OUTCOMES = ("pass", "fail")
RESETTERS = ("owner",)  # who may lift a brake; a rule, a model or the system may not
_DDL = """
CREATE TABLE IF NOT EXISTS attempts (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT NOT NULL,
    diff_sha256 TEXT NOT NULL,
    error_fp TEXT,
    outcome TEXT NOT NULL,
    receipt_id TEXT,
    agent TEXT,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brake_resets (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT NOT NULL,
    by TEXT NOT NULL,
    reason TEXT NOT NULL,
    after_seq INTEGER NOT NULL,
    ts TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""
    cites: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)


class Attempts:
    def __init__(self, store: MemoryStore, brake_at: int = BRAKE_AT) -> None:
        self.store = store
        self.db: sqlite3.Connection = store.db
        self.brake_at = brake_at
        self.db.executescript(_DDL)

    def record(  # one row per try, written after the judge's verdict
        self,
        intent_id: str,
        diff_sha256: str,
        outcome: str,
        error_fp: str | None = None,
        receipt_id: str | None = None,
        agent: str | None = None,
    ) -> int:
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        if outcome == "fail" and not error_fp:
            raise ValueError("a failed try needs its error_fp")
        cur = self.db.execute(
            "INSERT INTO attempts (intent_id, diff_sha256, error_fp, outcome, receipt_id, agent,"
            " ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (intent_id, diff_sha256, error_fp, outcome, receipt_id, agent, _now()),
        )
        self.db.commit()
        seq = int(cur.lastrowid or 0)
        self.store.record(
            {"kind": "attempt", "intent_id": intent_id, "outcome": outcome, "seq": seq}
        )
        return seq

    def history(self, intent_id: str) -> list[dict[str, Any]]:
        """Every try at the intent, oldest first: what a retry is given."""
        rows = self.db.execute(
            "SELECT seq, diff_sha256, error_fp, outcome, receipt_id, agent, ts FROM attempts"
            " WHERE intent_id = ? ORDER BY seq",
            (intent_id,),
        ).fetchall()
        keys = ("seq", "diff_sha256", "error_fp", "outcome", "receipt_id", "agent", "ts")
        return [dict(zip(keys, row, strict=True)) for row in rows]

    def failures_since_reset(self, intent_id: str) -> int:
        after = self._last_reset(intent_id)
        row = self.db.execute(
            "SELECT COUNT(*) FROM attempts WHERE intent_id = ? AND outcome = 'fail' AND seq > ?",
            (intent_id, after),
        ).fetchone()
        return int(row[0])

    def brake_on(self, intent_id: str) -> bool:
        return self.failures_since_reset(intent_id) >= self.brake_at

    def check(self, intent_id: str, diff_sha256: str) -> Verdict:
        """May this diff run for this intent?"""
        if self.brake_on(intent_id):
            return Verdict(False, f"BREAKER: {self.brake_at} failed tries; the owner must reset it")
        same = [
            h
            for h in self.history(intent_id)
            if h["diff_sha256"] == diff_sha256 and h["outcome"] == "fail"
        ]
        if same:
            return Verdict(
                False,
                "DEAD_END: this exact diff already failed for this intent",
                (f"attempt:{same[-1]['seq']}",),
            )
        return self._dead_ends(diff_sha256)

    def _dead_ends(self, diff_sha256: str) -> Verdict:
        warnings = []
        for item in self.store.items():
            if (item.diff or "").lower() != diff_sha256.lower() or not item.error_fp:
                continue
            if item.status is ItemStatus.VERIFIED and self.store.key(
                "dead", dead_key(item.error_fp, item.diff or "")
            ):
                return Verdict(False, f"DEAD_END: matches dead end {item.id}", (item.id,))
            if item.live:
                warnings.append(f"matches unverified dead end {item.id} ({item.source})")
        return Verdict(True, "", (), tuple(warnings))

    def reset(self, intent_id: str, by: str, reason: str) -> None:
        if by not in RESETTERS:
            raise ValueError(f"only {RESETTERS} may lift a brake, got {by!r}")
        if not reason.strip():
            raise ValueError("say why the brake is lifted")
        last = self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM attempts").fetchone()[0]
        self.db.execute(
            "INSERT INTO brake_resets (intent_id, by, reason, after_seq, ts)"
            " VALUES (?, ?, ?, ?, ?)",
            (intent_id, by, reason, int(last), _now()),
        )
        self.db.commit()
        self.store.record({"kind": "breaker", "intent_id": intent_id, "action": "reset", "by": by})

    def _last_reset(self, intent_id: str) -> int:
        row = self.db.execute(
            "SELECT COALESCE(MAX(after_seq), 0) FROM brake_resets WHERE intent_id = ?",
            (intent_id,),
        ).fetchone()
        return int(row[0])

    def last_seq(self) -> int:
        return int(self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM attempts").fetchone()[0])


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
