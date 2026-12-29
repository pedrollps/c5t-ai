"""Presence receipts for the decision gate.

F0.1 stub: this module is the only writer of `presence_receipts`. F1 replaces
`issue_receipt` with the real Windows presence check; agents never call it.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Final

TTL_S: Final[int] = 120
TARGET_STATUS: Final[str] = "DECIDED"


def _row_dict(row: sqlite3.Row | None, what: str) -> dict[str, object]:
    if row is None:
        raise ValueError(f"{what} not found")
    return {key: row[key] for key in row.keys()}  # noqa: SIM118 - sqlite3.Row iterates values


def decision_hash(
    conn: sqlite3.Connection,
    decision_id: str,
    option_id: str,
    actor_id: str,
    target_status: str = TARGET_STATUS,
) -> str:
    """Hash the decision, chosen option, assumptions, evidence and actor."""
    decision = _row_dict(
        conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone(),
        f"decision {decision_id}",
    )
    option = _row_dict(
        conn.execute(
            "SELECT * FROM options WHERE option_id = ? AND decision_id = ?",
            (option_id, decision_id),
        ).fetchone(),
        f"option {decision_id}/{option_id}",
    )
    assumptions = [
        _row_dict(row, "assumption")
        for row in conn.execute(
            "SELECT * FROM assumptions WHERE decision_id = ? ORDER BY assumption_id",
            (decision_id,),
        )
    ]
    evidence = [
        _row_dict(row, "evidence")
        for row in conn.execute(
            "SELECT * FROM evidence WHERE decision_id = ? ORDER BY evidence_id",
            (decision_id,),
        )
    ]
    payload = {
        "decision": decision,
        "option": option,
        "assumptions": assumptions,
        "evidence": evidence,
        "actor_id": actor_id,
        "target_status": target_status,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def issue_receipt(
    conn: sqlite3.Connection,
    decision_id: str,
    option_id: str,
    *,
    actor_id: str,
    ttl_s: int = TTL_S,
) -> dict[str, str]:
    """Create a single-use receipt for a valid decision option.

    This is a test/F0.1 stub. The real Windows presence writer lands in F1.
    """
    digest = decision_hash(conn, decision_id, option_id, actor_id)
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=ttl_s)
    receipt_id = f"PR-{secrets.token_hex(8)}"
    nonce = secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO presence_receipts"
        " (receipt_id, decision_id, option_id, decision_hash, actor_id,"
        " target_status, verification_method, nonce, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            receipt_id,
            decision_id,
            option_id,
            digest,
            actor_id,
            TARGET_STATUS,
            "stub_f01",
            nonce,
            now.isoformat(timespec="seconds"),
            expires.isoformat(timespec="seconds"),
        ),
    )
    return {
        "receipt_id": receipt_id,
        "nonce": nonce,
        "expires_at": expires.isoformat(timespec="seconds"),
    }
