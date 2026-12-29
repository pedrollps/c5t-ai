"""Intent lifecycle: list, events, refs, reopen, note, cancel, new.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import json
import sqlite3
import uuid
from pathlib import Path

from . import db
from .intent_model import (
    _VERIFY_ACTIONS,
    EXTERNAL_REF_ACTION,
    EXTERNAL_REF_PROVIDER,
    EXTERNAL_REF_SOURCES,
    INTENT_LIST_DEFAULT_LIMIT,
    INTENT_LIST_MAX_LIMIT,
    MAX_LIFECYCLE_TEXT,
    STATUSES,
    ExternalRefSetResult,
    Intent,
    IntentConflict,
    IntentEventRecord,
    IntentNote,
    IntentPage,
    IntentSpec,
    IntentStatusError,
    IntentValidationError,
    IntentVerificationError,
    InvalidExternalRef,
)
from .intent_paths import (
    _reject_chore_production,
    current_branch,
)
from .intent_store import (
    _last_verify,
    _latest_event_rows,
    _latest_event_value,
    _project_external_ref,
    _row_to_intent,
    _validate_spec,
    find_open_intent,
    get_intent,
    validate_external_ref,
)

__all__ = [
    "_lifecycle_text",
    "_log",
    "cancel_intent",
    "external_ref_set",
    "intent_events",
    "list_intents",
    "new_intent",
    "note_intent",
    "reopen_intent",
]


def _validate_intent_page(limit: int, offset: int, status: str | None) -> None:
    if limit < 1 or limit > INTENT_LIST_MAX_LIMIT:
        raise IntentValidationError(f"limit must be between 1 and {INTENT_LIST_MAX_LIMIT}")
    if offset < 0:
        raise IntentValidationError("offset must be zero or greater")
    if status is not None and status not in STATUSES:
        raise IntentValidationError(f"unknown status: {status}")


def list_intents(
    conn: sqlite3.Connection,
    *,
    branch: str | None = None,
    status: str | None = None,
    limit: int = INTENT_LIST_DEFAULT_LIMIT,
    offset: int = 0,
) -> IntentPage:
    """Project intents with the latest external ref and verification event."""
    _validate_intent_page(limit, offset, status)
    conditions: list[str] = []
    params: list[object] = []
    if branch is not None:
        conditions.append("branch = ?")
        params.append(branch)
    if status is None:
        conditions.append("status NOT IN ('superseded', 'canceled')")
    else:
        conditions.append("status = ?")
        params.append(status)
    where = " WHERE " + " AND ".join(conditions)
    count_query = f"SELECT COUNT(*) FROM change_intents{where}"  # noqa: S608
    count_row = conn.execute(count_query, params).fetchone()
    total = 0 if count_row is None else int(count_row[0])
    rows = conn.execute(
        f"SELECT * FROM change_intents{where}"  # noqa: S608 - static fragments, values bind
        " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    intent_ids = [str(row["intent_id"]) for row in rows]
    refs = _latest_event_rows(conn, intent_ids, (EXTERNAL_REF_ACTION,))
    verifies = _latest_event_rows(conn, intent_ids, _VERIFY_ACTIONS)
    items: list[dict[str, object]] = []
    for row in rows:
        intent_id = str(row["intent_id"])
        item = _row_to_intent(row).to_dict()
        ref_row = refs.get(intent_id)
        item["external_ref"] = (
            None if ref_row is None else _project_external_ref(intent_id, str(ref_row["detail"]))
        )
        verify_row = verifies.get(intent_id)
        item["last_verify"] = None if verify_row is None else _last_verify(verify_row)
        items.append(item)
    return IntentPage(tuple(items), total)


def intent_events(
    conn: sqlite3.Connection, intent_id: str, *, limit: int | None = None
) -> tuple[IntentEventRecord, ...]:
    """Return append-only events ordered by event_id ASC."""
    found = get_intent(conn, intent_id)
    if limit is not None and (limit < 1 or limit > INTENT_LIST_MAX_LIMIT):
        raise IntentValidationError(f"limit must be between 1 and {INTENT_LIST_MAX_LIMIT}")
    if limit is None:
        rows = conn.execute(
            "SELECT event_id, intent_id, ts, action, detail"
            " FROM change_intent_events WHERE intent_id = ? ORDER BY event_id ASC",
            (found.intent_id,),
        ).fetchall()
    else:
        selected = conn.execute(
            "SELECT event_id, intent_id, ts, action, detail"
            " FROM change_intent_events WHERE intent_id = ?"
            " ORDER BY event_id DESC LIMIT ?",
            (found.intent_id, limit),
        ).fetchall()
        rows = list(reversed(selected))
    return tuple(
        IntentEventRecord(
            int(row["event_id"]),
            str(row["intent_id"]),
            str(row["ts"]),
            str(row["action"]),
            str(row["detail"]),
        )
        for row in rows
    )


def external_ref_set(
    conn: sqlite3.Connection,
    intent_id: str,
    *,
    value: str,
    source: str = "human",
    now: str | None = None,
) -> ExternalRefSetResult:
    """Append one validated external_ref_set event; never touches change_intents."""
    cleaned_source = source.strip()
    if cleaned_source not in EXTERNAL_REF_SOURCES:
        raise IntentValidationError(
            "source must be one of: " + ", ".join(sorted(EXTERNAL_REF_SOURCES))
        )
    external_id, url = validate_external_ref(value)
    found = get_intent(conn, intent_id)
    if found.status not in {"open", "verified", "failed"}:
        raise IntentStatusError(f"external ref is not allowed for intent status {found.status}")
    timestamp = now or db.utc_now()
    payload: dict[str, object] = {
        "entity_id": found.intent_id,
        "provider": EXTERNAL_REF_PROVIDER,
        "external_id": external_id,
        "source": cleaned_source,
        "validated_at": timestamp,
    }
    if url is not None:
        payload["url"] = url
    detail = json.dumps(payload, sort_keys=True)
    if len(detail) > MAX_LIFECYCLE_TEXT:
        raise InvalidExternalRef("invalid external ref: payload exceeds 2000 characters")
    with db.transaction(conn):
        event_id = _log(conn, found.intent_id, EXTERNAL_REF_ACTION, detail, timestamp)
    return ExternalRefSetResult(
        intent_id=found.intent_id,
        event_id=event_id,
        ts=timestamp,
        provider=EXTERNAL_REF_PROVIDER,
        external_id=external_id,
        url=url,
        source=cleaned_source,
    )


def _require_reopenable(found: Intent, branch: str | None) -> None:
    if branch is not None and (branch == "" or found.branch != branch):
        raise IntentVerificationError(f"intent branch does not match {branch!r}")
    if found.status not in {"verified", "failed"}:
        raise IntentVerificationError(f"intent is {found.status}, not reopenable")


def _check_other_open_intent(conn: sqlite3.Connection, intent_id: str) -> None:
    other = conn.execute(
        "SELECT intent_id FROM change_intents WHERE status = 'open' AND intent_id != ?"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (intent_id,),
    ).fetchone()
    if other is not None:
        raise IntentConflict(f"another intent is open: {other[0]}")


def reopen_intent(
    conn: sqlite3.Connection,
    intent_id: str,
    *,
    reason: str | None = None,
    branch: str | None = None,
    now: str | None = None,
) -> Intent:
    """Reopen a verified or failed intent so its scope can change again."""
    cleaned_reason = "" if reason is None else _lifecycle_text(reason, "reason")
    found = get_intent(conn, intent_id)
    _require_reopenable(found, branch)
    _check_other_open_intent(conn, intent_id)
    timestamp = now or db.utc_now()
    old_proof: dict[str, object] = {
        "status": found.status,
        "base_sha": found.base_sha,
        "scope_sha": found.scope_sha,
        "detail": found.detail,
        "verified_at": found.verified_at,
    }
    failed_scope = ""
    if found.status == "failed":
        failed_scope = _latest_event_value(conn, intent_id, "failed", "failed_scope_sha")
    event: dict[str, object] = {"reason": cleaned_reason, "old_proof": old_proof}
    if failed_scope:
        event["failed_scope_sha"] = failed_scope
    with db.transaction(conn):
        query = "SELECT intent_id FROM change_intents WHERE status = 'open' AND intent_id != ?"
        params: list[object] = [intent_id]
        if branch is not None:
            query += " AND branch = ?"
            params.append(branch)
        other = conn.execute(
            query + " ORDER BY created_at DESC, rowid DESC LIMIT 1", params
        ).fetchone()
        if other is not None:
            raise IntentConflict(f"another intent is open: {other[0]}")
        updated = conn.execute(
            "UPDATE change_intents SET status = 'open', verified_at = NULL,"
            " detail = 'reopened', base_sha = '', scope_sha = ''"
            " WHERE intent_id = ? AND status IN ('verified', 'failed')",
            (intent_id,),
        )
        if updated.rowcount != 1:
            raise IntentVerificationError("intent is no longer reopenable")
        _log(conn, intent_id, "reopened", json.dumps(event, sort_keys=True), timestamp)
    return get_intent(conn, intent_id)


def _log(conn: sqlite3.Connection, intent_id: str, action: str, detail: str, now: str) -> int:
    cursor = conn.execute(
        "INSERT INTO change_intent_events(intent_id, ts, action, detail) VALUES (?, ?, ?, ?)",
        (intent_id, now, action, detail),
    )
    return int(cursor.lastrowid or 0)


def _lifecycle_text(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise IntentValidationError(f"{field} must not be empty")
    if len(text) > MAX_LIFECYCLE_TEXT:
        raise IntentValidationError(f"{field} exceeds {MAX_LIFECYCLE_TEXT} characters")
    return text


def note_intent(
    conn: sqlite3.Connection,
    intent_id: str,
    *,
    text: str,
    now: str | None = None,
) -> IntentNote:
    """Append a note event without changing status or proof."""
    cleaned = _lifecycle_text(text, "note")
    found = get_intent(conn, intent_id)
    timestamp = now or db.utc_now()
    with db.transaction(conn):
        event_id = _log(
            conn,
            found.intent_id,
            "note",
            json.dumps({"text": cleaned}, sort_keys=True),
            timestamp,
        )
    return IntentNote(event_id, found.intent_id, timestamp, cleaned)


def cancel_intent(
    conn: sqlite3.Connection,
    intent_id: str,
    *,
    reason: str,
    now: str | None = None,
) -> Intent:
    """Cancel an open, failed or verified intent; canceled is terminal."""
    cleaned = _lifecycle_text(reason, "reason")
    found = get_intent(conn, intent_id)
    if found.status not in {"open", "failed", "verified"}:
        raise IntentVerificationError(f"intent is {found.status}, not cancelable")
    timestamp = now or db.utc_now()
    old_proof = {
        "status": found.status,
        "base_sha": found.base_sha,
        "scope_sha": found.scope_sha,
        "detail": found.detail,
        "verified_at": found.verified_at,
    }
    event = {
        "reason": cleaned,
        "from_status": found.status,
        "old_proof": old_proof,
    }
    with db.transaction(conn):
        updated = conn.execute(
            "UPDATE change_intents SET status = 'canceled', verified_at = NULL,"
            " detail = ?, base_sha = '', scope_sha = ''"
            " WHERE intent_id = ? AND status = ?",
            (cleaned, found.intent_id, found.status),
        )
        if updated.rowcount != 1:
            raise IntentVerificationError("intent is no longer cancelable")
        _log(
            conn,
            found.intent_id,
            "canceled",
            json.dumps(event, sort_keys=True),
            timestamp,
        )
    return get_intent(conn, found.intent_id)


def _replacement_reason(replace: bool, replace_reason: str | None) -> str:
    if replace:
        cleaned_reason = "" if replace_reason is None else _lifecycle_text(replace_reason, "reason")
    else:
        if replace_reason is not None:
            raise IntentValidationError("replace_reason requires replace")
        cleaned_reason = ""
    return cleaned_reason


def _insert_open_intent(
    conn: sqlite3.Connection,
    intent_id: str,
    timestamp: str,
    valid: IntentSpec,
    scope_json: str,
    tests_json: str,
    branch: str,
) -> None:
    conn.execute(
        "INSERT INTO change_intents"
        " (intent_id, created_at, kind, title, hypothesis, evidence, metric_name,"
        " metric_unit, baseline, target, comparator, method, scope_json, tests_json,"
        " risk, branch, status, detail)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', '')",
        (
            intent_id,
            timestamp,
            valid.kind,
            valid.title,
            valid.hypothesis,
            valid.evidence,
            valid.metric_name,
            valid.metric_unit,
            valid.baseline,
            valid.target,
            valid.comparator,
            valid.method,
            scope_json,
            tests_json,
            valid.risk,
            branch,
        ),
    )


def new_intent(
    conn: sqlite3.Connection,
    spec: IntentSpec,
    *,
    replace: bool = False,
    replace_reason: str | None = None,
    repo: Path | None = None,
    now: str | None = None,
) -> Intent:
    """Create an intent; replace only an open one, with a recorded reason."""
    valid = _validate_spec(spec)
    _reject_chore_production(valid.kind, valid.scope)
    branch = "" if repo is None else current_branch(repo)
    cleaned_reason = _replacement_reason(replace, replace_reason)
    intent_id = f"CI-{uuid.uuid4().hex[:12]}"
    timestamp = now or db.utc_now()
    scope_json = json.dumps(list(valid.scope))
    tests_json = json.dumps(list(valid.tests))
    with db.transaction(conn):
        current = find_open_intent(conn) if repo is None else find_open_intent(conn, branch=branch)
        if current is not None and not replace:
            raise IntentConflict(f"open intent exists: {current.intent_id} (use replace)")
        if current is not None:
            updated = conn.execute(
                "UPDATE change_intents SET status = 'superseded', detail = ?"
                " WHERE intent_id = ? AND status = 'open'",
                (f"superseded by {intent_id}", current.intent_id),
            )
            if updated.rowcount != 1:
                raise IntentConflict(f"open intent changed: {current.intent_id}")
            _log(
                conn,
                current.intent_id,
                "superseded",
                json.dumps({"reason": cleaned_reason, "replaced_by": intent_id}, sort_keys=True),
                timestamp,
            )
        _insert_open_intent(conn, intent_id, timestamp, valid, scope_json, tests_json, branch)
        _log(conn, intent_id, "created", valid.kind, timestamp)
        if current is not None:
            _log(
                conn,
                intent_id,
                "supersedes",
                json.dumps({"replaced": current.intent_id}, sort_keys=True),
                timestamp,
            )
    return get_intent(conn, intent_id)
