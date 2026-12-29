"""Decision state machine for the F1 contract.

The agent can propose and prepare; only the operator can decide, and only with
a valid presence receipt. Every transition writes an append-only event.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import sqlite3
from dataclasses import asdict, dataclass
from typing import Final

from c5t.core import db, policy, receipt_schema

from . import presence

STATUSES: Final[frozenset[str]] = frozenset({"PROPOSED", "READY", "DECIDED", "SUPERSEDED"})
TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "PROPOSED": frozenset({"READY", "SUPERSEDED"}),
    "READY": frozenset({"DECIDED", "SUPERSEDED"}),
    "DECIDED": frozenset(),
    "SUPERSEDED": frozenset(),
}
CONFIDENCES: Final[frozenset[str]] = frozenset(receipt_schema.ORIGINS)
# shortcut: units are shape-checked only (Pint is not a core dependency);
# check dimensions with Pint at this boundary once F1.3 adds it.
_UNIT_RE: Final[re.Pattern[str]] = re.compile(
    r"[A-Za-z0-9_ */.^()%+\-\u00b0\u00b5\u03a9\u00b7]{0,32}"
)


@dataclass(frozen=True)
class Actor:
    """Who is acting; callsigns belong to the UI, not the database."""

    kind: str
    id: str
    source: str = "service"
    session_id: str = ""


class DecisionError(Exception):
    """Base class for decision contract violations."""


class DecisionNotFound(DecisionError):
    """The requested decision does not exist."""


class DecisionTransitionError(DecisionError):
    """The requested state transition is not allowed."""


class DecisionPermissionError(DecisionError):
    """Only the operator can decide."""


class DecisionPresenceError(DecisionError):
    """A decision requires a valid, unused presence receipt."""


class AssumptionError(DecisionError):
    """An assumption failed validation at the boundary."""


@dataclass(frozen=True)
class Assumption:
    """An explicit assumption a decision relies on; COMPUTED needs a run_id."""

    name: str
    value: str
    unit: str
    source: str
    confidence: str
    run_id: str = ""


def get_decision(conn: sqlite3.Connection, decision_id: str) -> dict[str, object]:
    """Return a decision row as a plain mapping."""
    row = conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone()
    if row is None:
        raise DecisionNotFound(f"decision not found: {decision_id}")
    return {key: row[key] for key in row.keys()}  # noqa: SIM118 - sqlite3.Row iterates values


def _validate_presence(row: sqlite3.Row | None, decision_id: str, actor: Actor) -> None:
    if row is None:
        raise DecisionPresenceError("presence receipt not found")
    if row["decision_id"] != decision_id:
        raise DecisionPresenceError("receipt belongs to another decision")
    if row["used_at"] is not None:
        raise DecisionPresenceError("presence receipt already used")
    if row["actor_id"] != actor.id:
        raise DecisionPresenceError("receipt belongs to another actor")
    if row["target_status"] != presence.TARGET_STATUS:
        raise DecisionPresenceError("receipt targets another action")


def _consume_receipt(
    conn: sqlite3.Connection,
    decision_id: str,
    receipt_id: str,
    actor: Actor,
) -> str:
    """Atomically consume a receipt and return its option id."""
    row = conn.execute(
        "SELECT * FROM presence_receipts WHERE receipt_id = ?", (receipt_id,)
    ).fetchone()
    _validate_presence(row, decision_id, actor)
    option_id = str(row["option_id"])
    try:
        expected = presence.decision_hash(conn, decision_id, option_id, actor.id)
    except ValueError as exc:
        raise DecisionPresenceError("receipt references a missing decision/option") from exc
    now = db.utc_now()
    updated = conn.execute(
        "UPDATE presence_receipts SET used_at = ?"
        " WHERE receipt_id = ? AND used_at IS NULL AND expires_at > ?"
        " AND decision_id = ? AND option_id = ? AND decision_hash = ?"
        " AND actor_id = ? AND target_status = ?",
        (
            now,
            receipt_id,
            now,
            decision_id,
            option_id,
            expected,
            actor.id,
            presence.TARGET_STATUS,
        ),
    )
    if updated.rowcount != 1:
        raise DecisionPresenceError("presence receipt invalid, expired or already used")
    option = conn.execute(
        "SELECT option_id FROM options WHERE option_id = ? AND decision_id = ?",
        (option_id, decision_id),
    ).fetchone()
    if option is None:
        raise DecisionPresenceError("receipt option is not part of the decision")
    return option_id


def _validate_actor(actor: Actor) -> None:
    if receipt_schema.problems("actor", {"kind": actor.kind, "id": actor.id}):
        raise DecisionPermissionError("invalid actor")


def _check_transition(current: str, target: str) -> None:
    if target not in STATUSES:
        raise DecisionTransitionError(f"unknown target status: {target}")
    if target not in TRANSITIONS.get(current, frozenset()):
        raise DecisionTransitionError(f"transition not allowed: {current} -> {target}")


def _check_decide(actor: Actor, reason: str, receipt_id: str | None) -> str:
    if actor.kind != "human" or actor.id != policy.operator_id():
        raise DecisionPermissionError("only the human operator can decide")
    if not reason.strip():
        raise DecisionTransitionError("a decision requires a rationale")
    if receipt_id is None:
        raise DecisionPresenceError("a decision requires a presence receipt")
    return receipt_id


def _insert_event(
    conn: sqlite3.Connection,
    decision_id: str,
    current: str,
    target: str,
    actor: Actor,
    reason: str,
    now: str,
) -> None:
    conn.execute(
        "INSERT INTO decision_events"
        " (decision_id, ts, from_status, to_status, actor_kind, actor_id,"
        " source, session_id, reason)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            decision_id,
            now,
            current,
            target,
            actor.kind,
            actor.id,
            actor.source,
            actor.session_id,
            reason,
        ),
    )


def _set_status(
    conn: sqlite3.Connection,
    decision_id: str,
    current: str,
    target: str,
    actor: Actor,
    reason: str,
) -> None:
    now = db.utc_now()
    with db.transaction(conn):
        conn.execute(
            "UPDATE decisions SET status = ?, updated_at = ? WHERE decision_id = ?",
            (target, now, decision_id),
        )
        _insert_event(conn, decision_id, current, target, actor, reason, now)


def _decide(
    conn: sqlite3.Connection,
    decision_id: str,
    current: str,
    actor: Actor,
    reason: str,
    receipt_id: str | None,
) -> None:
    receipt = _check_decide(actor, reason, receipt_id)
    now = db.utc_now()
    with db.transaction(conn):
        option_id = _consume_receipt(conn, decision_id, receipt, actor)
        updated = conn.execute(
            "UPDATE decisions"
            " SET status = 'DECIDED', chosen_option_id = ?, rationale = ?,"
            " presence_receipt_id = ?, updated_at = ?, decided_at = ?, decided_by = ?"
            " WHERE decision_id = ? AND status = 'READY'",
            (option_id, reason, receipt, now, now, actor.id, decision_id),
        )
        if updated.rowcount != 1:
            raise DecisionTransitionError("decision is no longer READY")
        _insert_event(conn, decision_id, current, "DECIDED", actor, reason, now)


def transition(
    conn: sqlite3.Connection,
    decision_id: str,
    target: str,
    *,
    actor: Actor,
    receipt_id: str | None = None,
    reason: str = "",
) -> dict[str, object]:
    """Move a decision through the allowed state machine and log the event."""
    _validate_actor(actor)
    decision = get_decision(conn, decision_id)
    current = str(decision["status"])
    _check_transition(current, target)
    if target == "DECIDED":
        _decide(conn, decision_id, current, actor, reason, receipt_id)
    else:
        _set_status(conn, decision_id, current, target, actor, reason)
    return get_decision(conn, decision_id)


def _rows(conn: sqlite3.Connection, sql: str, args: tuple[object, ...]) -> list[dict[str, object]]:
    return [{key: row[key] for key in row.keys()} for row in conn.execute(sql, args)]  # noqa: SIM118


def show(conn: sqlite3.Connection, decision_id: str) -> dict[str, object]:
    """Decision + options + assumptions + evidence + last event + successors."""
    by_decision = (decision_id,)
    events = _rows(
        conn,
        "SELECT * FROM decision_events WHERE decision_id = ? ORDER BY event_id DESC LIMIT 1",
        by_decision,
    )
    return {
        "decision": get_decision(conn, decision_id),
        "options": _rows(
            conn, "SELECT * FROM options WHERE decision_id = ? ORDER BY rank, label", by_decision
        ),
        "assumptions": _rows(
            conn, "SELECT * FROM assumptions WHERE decision_id = ? ORDER BY name", by_decision
        ),
        "evidence": _rows(
            conn, "SELECT * FROM evidence WHERE decision_id = ? ORDER BY evidence_id", by_decision
        ),
        "last_event": events[0] if events else None,
        "successors": _rows(
            conn,
            "SELECT decision_id, status FROM decisions"
            " WHERE json_extract(context_json, '$.supersedes') = ? ORDER BY created_at",
            by_decision,
        ),
    }


def _log(
    conn: sqlite3.Connection,
    decision_id: str,
    actor: Actor,
    reason: str,
    payload: dict[str, object],
) -> None:
    """Append a same-status event (flag, assumption change); never touches the decision row."""
    status = str(get_decision(conn, decision_id)["status"])
    conn.execute(
        "INSERT INTO decision_events"
        " (decision_id, ts, from_status, to_status, actor_kind, actor_id,"
        " source, session_id, reason, payload_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            decision_id,
            db.utc_now(),
            status,
            status,
            actor.kind,
            actor.id,
            actor.source,
            actor.session_id,
            reason,
            json.dumps(payload, sort_keys=True),
        ),
    )


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


def check_assumption(assumption: Assumption) -> None:
    """Boundary validation: name, source, confidence, run_id and unit shape."""
    if not assumption.name.strip() or not assumption.source.strip():
        raise AssumptionError("an assumption needs a name and a source")
    if assumption.confidence not in CONFIDENCES:
        raise AssumptionError(f"confidence must be one of {sorted(CONFIDENCES)}")
    if assumption.confidence == "COMPUTED" and not assumption.run_id:
        raise AssumptionError("COMPUTED needs a run_id")
    if not _UNIT_RE.fullmatch(assumption.unit):
        raise AssumptionError(f"invalid unit: {assumption.unit!r}")
    if assumption.unit and not _is_number(assumption.value):
        raise AssumptionError("a value with a unit must be a finite number")


def _open_successor(conn: sqlite3.Connection, old_id: str, actor: Actor, reason: str) -> str:
    """Open (or reuse) the PROPOSED decision that will supersede a DECIDED one."""
    linked = "json_extract(context_json, '$.supersedes') = ?"
    row = conn.execute(
        f"SELECT decision_id FROM decisions WHERE {linked}"  # noqa: S608 - constant fragment
        " AND status IN ('PROPOSED', 'READY') ORDER BY created_at DESC LIMIT 1",
        (old_id,),
    ).fetchone()
    if row is not None:
        return str(row[0])
    count = conn.execute(
        f"SELECT count(*) FROM decisions WHERE {linked}",  # noqa: S608 - constant fragment
        (old_id,),
    ).fetchone()[0]
    new_id = f"{old_id}-R{count + 1}"
    now = db.utc_now()
    conn.execute(
        "INSERT INTO decisions (decision_id, project, title, question, status, data_class,"
        " context_json, created_at, updated_at)"
        " SELECT ?, project, title, question, 'PROPOSED', data_class,"
        " json_set(context_json, '$.supersedes', ?, '$.reevaluation_reason', ?), ?, ?"
        " FROM decisions WHERE decision_id = ?",
        (new_id, old_id, reason, now, now, old_id),
    )
    conn.execute(
        "INSERT INTO options (option_id, decision_id, label, summary, tradeoffs, rank, created_at)"
        " SELECT ? || ':' || label, ?, label, summary, tradeoffs, rank, ?"
        " FROM options WHERE decision_id = ?",
        (new_id, new_id, now, old_id),
    )
    conn.execute(
        "INSERT INTO assumptions (assumption_id, decision_id, name, value, unit, source,"
        " confidence, validated, created_at, updated_at)"
        " SELECT ? || ':' || name, ?, name, value, unit, source, confidence, validated, ?, ?"
        " FROM assumptions WHERE decision_id = ?",
        (new_id, new_id, now, now, old_id),
    )
    _log(conn, new_id, actor, f"reevaluation of {old_id}: {reason}", {"supersedes": old_id})
    _log(conn, old_id, actor, f"flagged for reevaluation: {reason}", {"successor": new_id})
    return new_id


def _open_status(conn: sqlite3.Connection, decision_id: str) -> str:
    status = str(get_decision(conn, decision_id)["status"])
    if status == "SUPERSEDED":
        raise DecisionTransitionError("decision is SUPERSEDED")
    return status


def _upsert_assumption(
    conn: sqlite3.Connection, decision_id: str, assumption: Assumption, actor: Actor
) -> None:
    now = db.utc_now()
    conn.execute(
        "INSERT INTO assumptions (assumption_id, decision_id, name, value, unit, source,"
        " confidence, validated, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)"
        " ON CONFLICT (decision_id, name) DO UPDATE SET value = excluded.value,"
        " unit = excluded.unit, source = excluded.source, confidence = excluded.confidence,"
        " validated = 0, updated_at = excluded.updated_at",
        (
            f"{decision_id}:{assumption.name}",
            decision_id,
            assumption.name,
            assumption.value,
            assumption.unit,
            assumption.source,
            assumption.confidence,
            now,
            now,
        ),
    )
    if assumption.confidence == "COMPUTED":
        _computed_evidence(conn, decision_id, assumption, now)
    _log(conn, decision_id, actor, f"assumption set: {assumption.name}", asdict(assumption))


def _computed_evidence(
    conn: sqlite3.Connection, decision_id: str, assumption: Assumption, now: str
) -> None:
    (assumption_id,) = conn.execute(
        "SELECT assumption_id FROM assumptions WHERE decision_id = ? AND name = ?",
        (decision_id, assumption.name),
    ).fetchone()
    try:
        conn.execute(
            "INSERT INTO evidence (evidence_id, decision_id, assumption_id, kind, summary,"
            " run_id, created_at) VALUES (?, ?, ?, 'COMPUTED', ?, ?, ?)",
            (
                f"E-{secrets.token_hex(8)}",
                decision_id,
                assumption_id,
                f"{assumption.name} = {assumption.value} {assumption.unit}".strip(),
                assumption.run_id,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise AssumptionError(f"unknown run_id: {assumption.run_id}") from exc


def _unchanged(conn: sqlite3.Connection, decision_id: str, assumption: Assumption) -> bool:
    row = conn.execute(
        "SELECT value, unit, source, confidence FROM assumptions"
        " WHERE decision_id = ? AND name = ?",
        (decision_id, assumption.name),
    ).fetchone()
    wanted = (assumption.value, assumption.unit, assumption.source, assumption.confidence)
    return row is not None and tuple(row) == wanted


def set_assumption(
    conn: sqlite3.Connection, decision_id: str, assumption: Assumption, *, actor: Actor
) -> dict[str, object]:
    """Create/update an assumption; on a DECIDED decision, open a successor instead.

    A DECIDED record is never mutated: the change lands on a new PROPOSED decision
    whose context_json.supersedes names the old one, and both get an event.
    """
    _validate_actor(actor)
    check_assumption(assumption)
    with db.transaction(conn):
        status = _open_status(conn, decision_id)
        if _unchanged(conn, decision_id, assumption):
            return {"decision_id": decision_id, "changed": False, "successor": None}
        target = decision_id
        if status == "DECIDED":
            reason = f"assumption {assumption.name} changed"
            target = _open_successor(conn, decision_id, actor, reason)
        _upsert_assumption(conn, target, assumption, actor)
    successor = target if target != decision_id else None
    return {"decision_id": decision_id, "changed": True, "successor": successor}


def reevaluate(
    conn: sqlite3.Connection, decision_id: str, *, actor: Actor, reason: str
) -> dict[str, object]:
    """Flag an open decision for review, or open a successor for a DECIDED one."""
    _validate_actor(actor)
    if not reason.strip():
        raise DecisionTransitionError("reevaluate needs a reason")
    successor: str | None = None
    with db.transaction(conn):
        if _open_status(conn, decision_id) == "DECIDED":
            successor = _open_successor(conn, decision_id, actor, reason)
        else:
            _log(conn, decision_id, actor, f"flagged for reevaluation: {reason}", {})
    return {"decision_id": decision_id, "successor": successor}
