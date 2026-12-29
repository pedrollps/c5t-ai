"""Builds the read-only overview the ops screen shows: the brake of every intent and every dead end.

The ui never opens SQLite (plan stage 11); it runs `c5t-session overview` and reads this JSON.
Dead ends keep their seal: a VERIFIED one blocks a repeat, an UNVERIFIED (imported) one only warns.
"""

from __future__ import annotations

from typing import Any

from .attempts import Attempts
from .store import MemoryStore

TEXT_CHARS = 160


def brake_rows(attempts: Attempts) -> list[dict[str, Any]]:
    """One row per intent that has a try: counts, brake state and the last reset."""
    db = attempts.db
    rows = db.execute(
        "SELECT intent_id, COUNT(*), SUM(outcome = 'fail'), MAX(ts) FROM attempts"
        " GROUP BY intent_id ORDER BY intent_id"
    ).fetchall()
    out = []
    for intent, tries, fails, last_at in rows:
        reset = db.execute(
            "SELECT by, reason, ts FROM brake_resets WHERE intent_id = ? ORDER BY seq DESC LIMIT 1",
            (intent,),
        ).fetchone()
        out.append(
            {
                "intent_id": intent,
                "tries": int(tries),
                "fails": int(fails or 0),
                "fails_since_reset": attempts.failures_since_reset(intent),
                "brake_on": attempts.brake_on(intent),
                "last_at": last_at,
                "last_reset": dict(zip(("by", "reason", "at"), reset, strict=True))
                if reset
                else None,
            }
        )
    return out


def dead_end_rows(store: MemoryStore) -> list[dict[str, Any]]:
    """Every dead-end item, live ones first, with a short text."""
    rows = [
        {
            "id": item.id,
            "status": item.status.value,
            "source": item.source,
            "scope": item.scope,
            "error_fp": item.error_fp,
            "diff": item.diff,
            "live": item.live,
            "text": item.text[:TEXT_CHARS],
        }
        for item in store.items()
        if item.kind == "dead_end"
    ]
    return sorted(rows, key=lambda r: (not r["live"], r["id"]))


def build(store: MemoryStore, attempts: Attempts) -> dict[str, Any]:
    return {
        "schema": "c5t.overview.v1",
        "brake_at": attempts.brake_at,
        "intents": brake_rows(attempts),
        "dead_ends": dead_end_rows(store),
    }
