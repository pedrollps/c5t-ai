"""Reading and validating intents and their external refs.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import json
import sqlite3
from collections.abc import Sequence
from typing import cast
from urllib.parse import urlsplit

from .intent_model import (
    _ENCODED_CONTROL,
    _REQUIRES_HYPOTHESIS,
    _REQUIRES_TESTS,
    EXTERNAL_REF_KEY,
    EXTERNAL_REF_MAX_LENGTH,
    EXTERNAL_REF_PATH,
    EXTERNAL_REF_PROVIDER,
    KINDS,
    RISKS,
    Intent,
    IntentNotFound,
    IntentScopeError,
    IntentSpec,
    IntentValidationError,
    InvalidExternalRef,
)

__all__ = [
    "_external_ref_problem",
    "_invalid_ref",
    "_last_verify",
    "_latest_event_rows",
    "_latest_event_value",
    "_project_external_ref",
    "_require",
    "_row_to_intent",
    "_validate_ref_key",
    "_validate_ref_url",
    "_validate_spec",
    "find_active_intent",
    "find_open_intent",
    "get_intent",
    "normalize_scope",
    "validate_external_ref",
]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise IntentValidationError(message)


def normalize_scope(entries: Sequence[str]) -> tuple[str, ...]:
    """Normalize scope entries to forward-slash repo-relative paths."""
    normalized: list[str] = []
    for raw in entries:
        text = raw.strip().replace("\\", "/")
        if text.startswith(("/", "../")) or ":" in text:
            raise IntentScopeError(f"invalid scope entry: {raw!r}")
        while text.startswith("./"):
            text = text[2:]
        text = text.strip("/")
        if not text or text == "..":
            raise IntentScopeError(f"invalid scope entry: {raw!r}")
        normalized.append(text)
    if not normalized:
        raise IntentScopeError("at least one scope entry is required")
    return tuple(dict.fromkeys(normalized))


def _validate_spec(spec: IntentSpec) -> IntentSpec:
    kind = spec.kind.strip().lower()
    _require(kind in KINDS, f"unknown intent kind: {spec.kind}")
    _require(bool(spec.title.strip()), "title is required")
    scope = normalize_scope(spec.scope)
    tests = tuple(item.strip() for item in spec.tests if item.strip())
    risk = spec.risk.strip().lower()
    _require(risk in RISKS, f"unknown risk: {spec.risk}")
    if kind in _REQUIRES_HYPOTHESIS:
        _require(bool(spec.hypothesis.strip()), f"{kind} requires a root-cause hypothesis")
        _require(bool(spec.evidence.strip()), f"{kind} requires evidence (file:line)")
    if kind in _REQUIRES_TESTS:
        _require(bool(tests), f"{kind} requires at least one test command")
    if kind in {"physics", "perf"}:
        metric = (
            spec.metric_name,
            spec.metric_unit,
            spec.baseline,
            spec.target,
            spec.comparator,
            spec.method,
        )
        _require(all(item.strip() for item in metric), f"{kind} requires all metric fields")
    return IntentSpec(
        kind=kind,
        title=spec.title.strip(),
        scope=scope,
        hypothesis=spec.hypothesis.strip(),
        evidence=spec.evidence.strip(),
        tests=tests,
        risk=risk,
        metric_name=spec.metric_name.strip(),
        metric_unit=spec.metric_unit.strip(),
        baseline=spec.baseline.strip(),
        target=spec.target.strip(),
        comparator=spec.comparator.strip(),
        method=spec.method.strip(),
    )


def _row_to_intent(row: sqlite3.Row) -> Intent:
    return Intent(
        intent_id=str(row["intent_id"]),
        created_at=str(row["created_at"]),
        kind=str(row["kind"]),
        title=str(row["title"]),
        hypothesis=str(row["hypothesis"]),
        evidence=str(row["evidence"]),
        metric_name=str(row["metric_name"]),
        metric_unit=str(row["metric_unit"]),
        baseline=str(row["baseline"]),
        target=str(row["target"]),
        comparator=str(row["comparator"]),
        method=str(row["method"]),
        scope=tuple(json.loads(str(row["scope_json"]))),
        tests=tuple(json.loads(str(row["tests_json"]))),
        risk=str(row["risk"]),
        status=str(row["status"]),
        verified_at=None if row["verified_at"] is None else str(row["verified_at"]),
        detail=str(row["detail"]),
        base_sha=str(row["base_sha"]),
        scope_sha=str(row["scope_sha"]),
        branch=str(row["branch"]),
    )


def get_intent(conn: sqlite3.Connection, intent_id: str) -> Intent:
    row = conn.execute("SELECT * FROM change_intents WHERE intent_id = ?", (intent_id,)).fetchone()
    if row is None:
        raise IntentNotFound(f"intent not found: {intent_id}")
    return _row_to_intent(row)


def find_open_intent(conn: sqlite3.Connection, *, branch: str | None = None) -> Intent | None:
    query = "SELECT * FROM change_intents WHERE status = 'open'"
    params: tuple[object, ...] = ()
    if branch is not None:
        if branch == "":
            return None
        query += " AND branch = ?"
        params = (branch,)
    row = conn.execute(query + " ORDER BY created_at DESC, rowid DESC LIMIT 1", params).fetchone()
    return None if row is None else _row_to_intent(row)


def find_active_intent(conn: sqlite3.Connection, *, branch: str | None = None) -> Intent | None:
    """Latest intent that can authorize a commit (open or already verified)."""
    query = "SELECT * FROM change_intents WHERE status IN ('open', 'verified')"
    params: tuple[object, ...] = ()
    if branch is not None:
        if branch == "":
            return None
        query += " AND branch = ?"
        params = (branch,)
    row = conn.execute(query + " ORDER BY created_at DESC, rowid DESC LIMIT 1", params).fetchone()
    return None if row is None else _row_to_intent(row)


def _latest_event_value(conn: sqlite3.Connection, intent_id: str, action: str, key: str) -> str:
    row = conn.execute(
        "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?"
        " ORDER BY event_id DESC LIMIT 1",
        (intent_id, action),
    ).fetchone()
    if row is None:
        return ""
    try:
        detail = json.loads(str(row[0]))
    except json.JSONDecodeError:
        return ""
    if not isinstance(detail, dict):
        return ""
    typed = cast(dict[str, object], detail)
    value = typed.get(key)
    return str(value) if value else ""


def _invalid_ref(reason: str) -> InvalidExternalRef:
    return InvalidExternalRef(f"invalid external ref: {reason}")


def _validate_ref_key(candidate: str) -> str:
    key = candidate.upper()
    if EXTERNAL_REF_KEY.match(key) is None:
        raise _invalid_ref("key must look like ALL-123")
    return key


def _validate_linear_host(host: str) -> None:
    labels = host.split(".")
    if host != "linear.app" and not (
        host.endswith(".linear.app") and all(labels) and len(labels) >= 3
    ):
        raise _invalid_ref("URL host must be linear.app")


def _validate_ref_url(value: str) -> tuple[str, str]:
    if _ENCODED_CONTROL.search(value.lower()) is not None:
        raise _invalid_ref("control characters are not allowed")
    split = urlsplit(value)
    if split.scheme != "https":
        raise _invalid_ref("only https URLs are allowed")
    if "@" in split.netloc:
        raise _invalid_ref("credentials are not allowed in the URL")
    _validate_linear_host(split.hostname or "")
    try:
        port = split.port
    except ValueError as exc:
        raise _invalid_ref("invalid URL port") from exc
    if port is not None:
        raise _invalid_ref("explicit ports are not allowed")
    if split.fragment or "#" in value:
        raise _invalid_ref("fragments are not allowed")
    match = EXTERNAL_REF_PATH.match(split.path)
    if match is None:
        raise _invalid_ref("URL must point to /<workspace>/issue/KEY")
    return _validate_ref_key(match.group(1)), value


def _validate_ref_text(raw: str) -> None:
    if not raw:
        raise _invalid_ref("value must not be empty")
    if len(raw) > EXTERNAL_REF_MAX_LENGTH:
        raise _invalid_ref(f"value exceeds {EXTERNAL_REF_MAX_LENGTH} characters")
    if not raw.isascii():
        raise _invalid_ref("non-ASCII characters are not allowed")
    if any(ord(char) < 32 or ord(char) == 127 for char in raw) or any(
        char.isspace() for char in raw
    ):
        raise _invalid_ref("whitespace and control characters are not allowed")
    if "\\" in raw:
        raise _invalid_ref("backslashes are not allowed")


def validate_external_ref(value: str) -> tuple[str, str | None]:
    """Return (external_id, url|None) for a Linear key or Linear issue URL."""
    raw = value.strip()
    _validate_ref_text(raw)
    if raw.startswith("https://"):
        return _validate_ref_url(raw)
    if any(marker in raw for marker in ("://", ":", "/")):
        raise _invalid_ref("expected KEY or https://linear.app URL")
    return _validate_ref_key(raw), None


def _external_ref_problem(provider: str, external_id: str, url: str | None) -> str:
    if provider != EXTERNAL_REF_PROVIDER:
        return "provider_invalid"
    if EXTERNAL_REF_KEY.match(external_id) is None:
        return "external_id_invalid"
    if url is not None:
        if not url.startswith("https://"):
            return "url_invalid"
        try:
            derived, _ = validate_external_ref(url)
        except InvalidExternalRef:
            return "url_invalid"
        if derived != external_id:
            return "external_id_mismatch"
    return ""


def _project_external_ref(intent_id: str, detail: str) -> dict[str, object]:
    projected: dict[str, object] = {
        "provider": "",
        "external_id": "",
        "url": None,
        "source": "",
        "validated_at": "",
        "valid": False,
        "reason": "unstructured",
    }
    try:
        parsed = json.loads(detail)
    except json.JSONDecodeError:
        return projected
    if not isinstance(parsed, dict):
        return projected
    payload = cast(dict[str, object], parsed)
    raw_url = payload.get("url")
    url = None if raw_url is None or raw_url == "" else str(raw_url)
    provider = str(payload.get("provider") or "")
    external_id = str(payload.get("external_id") or "")
    projected.update(
        {
            "provider": provider,
            "external_id": external_id,
            "url": url,
            "source": str(payload.get("source") or ""),
            "validated_at": str(payload.get("validated_at") or ""),
        }
    )
    reason = ""
    if payload.get("entity_id") != intent_id:
        reason = "entity_mismatch"
    else:
        reason = _external_ref_problem(provider, external_id, url)
    projected["valid"] = not reason
    projected["reason"] = reason
    return projected


def _latest_event_rows(
    conn: sqlite3.Connection, intent_ids: Sequence[str], actions: Sequence[str]
) -> dict[str, sqlite3.Row]:
    if not intent_ids:
        return {}
    id_slots = ",".join("?" for _ in intent_ids)
    action_slots = ",".join("?" for _ in actions)
    rows = conn.execute(
        "SELECT e.intent_id, e.event_id, e.ts, e.action, e.detail"  # noqa: S608
        " FROM change_intent_events AS e"
        " JOIN (SELECT intent_id, MAX(event_id) AS latest_id"
        "       FROM change_intent_events"
        f"       WHERE action IN ({action_slots}) AND intent_id IN ({id_slots})"
        "       GROUP BY intent_id) AS latest"
        " ON e.intent_id = latest.intent_id AND e.event_id = latest.latest_id",
        (*actions, *intent_ids),
    ).fetchall()
    return {str(row["intent_id"]): row for row in rows}


def _last_verify(row: sqlite3.Row) -> dict[str, object]:
    return {
        "event_id": int(row["event_id"]),
        "ts": str(row["ts"]),
        "action": str(row["action"]),
    }
