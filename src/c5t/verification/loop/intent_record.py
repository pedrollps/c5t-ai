"""Verification events, finishing an intent, scope hashes.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import hashlib
import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from . import db
from .intent_lifecycle import (
    _log,
)
from .intent_model import (
    INDETERMINATE,
    ConfigError,
    GitError,
    Intent,
    IntentVerificationError,
    VerifyOutcome,
    VerifyResult,
)
from .intent_paths import (
    _git,
)

__all__ = [
    "_event_for",
    "_finish",
    "_finish_error",
    "_indeterminate_event",
    "_needs_event",
    "_origin_event",
    "_package_event",
    "_record_event_only",
    "_rev_parse",
    "_scope_commit_entries",
    "_scope_index_entries",
    "_scope_worktree_entries",
    "_surface_event",
    "_worktree_blob",
    "scope_sha",
]


def _needs_event(outcome: VerifyOutcome) -> bool:
    return (
        outcome.status in {"invalid", "error", INDETERMINATE}
        or (outcome.status == "verified" and bool(outcome.origin_mode))
        or (outcome.status == "failed" and bool(outcome.failed_scope_sha))
    )


def _package_event(outcome: VerifyOutcome) -> dict[str, object]:
    event: dict[str, object] = {}
    if outcome.packages_base:
        event["packages_base"] = list(outcome.packages_base)
    if outcome.packages_current:
        event["packages_current"] = list(outcome.packages_current)
    return event


def _origin_event(outcome: VerifyOutcome) -> dict[str, object]:
    event: dict[str, object] = {}
    if outcome.side:
        event["side"] = outcome.side
    if outcome.command_index is not None:
        event["command_index"] = outcome.command_index
    if outcome.module:
        event["module"] = outcome.module
    if outcome.record is not None:
        event["record"] = outcome.record
    if outcome.origins_null:
        event["origins"] = None
    if outcome.missing_side is not None:
        event["missing_side"] = outcome.missing_side
    if outcome.imports_base is not None:
        event["imports_base"] = outcome.imports_base
    if outcome.imports_current is not None:
        event["imports_current"] = outcome.imports_current
    return event


def _surface_event(outcome: VerifyOutcome) -> dict[str, object]:
    """D1 detail: what changed on the judge surface and what the base refused to copy."""
    event: dict[str, object] = {}
    if outcome.judge_surface_changed:
        event["judge_surface_changed"] = True
        event["surface_paths"] = list(outcome.surface_paths)
    if outcome.surface_skipped:
        event["surface_skipped"] = list(outcome.surface_skipped)
    return event


def _event_for(outcome: VerifyOutcome) -> dict[str, object] | None:
    if not _needs_event(outcome):
        return None
    event: dict[str, object] = {}
    if outcome.reason:
        event["reason"] = outcome.reason
    if outcome.kind:
        event["kind"] = outcome.kind
    if outcome.status == "error":
        event["detail"] = outcome.detail
    if outcome.failed_scope_sha:
        event["failed_scope_sha"] = outcome.failed_scope_sha
    event.update(_package_event(outcome))
    event.update(_origin_event(outcome))
    if outcome.origins is not None:
        event["origins"] = outcome.origins
    if outcome.origin_mode:
        event["origin_mode"] = outcome.origin_mode
    event.update(_surface_event(outcome))
    return event


def _indeterminate_event(
    outcome: VerifyOutcome, extra: dict[str, object] | None = None
) -> dict[str, object]:
    """D1 payload: `{reason, judge_surface_changed, detalhes}`; never a status change."""
    detalhes: dict[str, object] = {"detail": outcome.detail}
    if outcome.base_rc is not None:
        detalhes["base_rc"] = outcome.base_rc
    if outcome.current_rc is not None:
        detalhes["current_rc"] = outcome.current_rc
    if outcome.surface_paths:
        detalhes["surface_paths"] = list(outcome.surface_paths)
    if outcome.surface_skipped:
        detalhes["surface_skipped"] = list(outcome.surface_skipped)
    for key, value in (extra or {}).items():
        detalhes.setdefault(key, value)
    return {
        "reason": outcome.reason,
        "judge_surface_changed": bool(outcome.judge_surface_changed),
        "detalhes": detalhes,
    }


def _record_event_only(
    conn: sqlite3.Connection,
    intent: Intent,
    outcome: VerifyOutcome,
    *,
    event: dict[str, object] | None = None,
) -> VerifyResult:
    """Log a verdict without touching `change_intents`: an INDETERMINATE is not a status.

    The intent stays `open`, so it is never mergeable and can be verified again after the
    judge surface stops changing. Only `verified`/`failed` move the row (`_finish`).
    """
    row = conn.execute(
        "SELECT status FROM change_intents WHERE intent_id = ?", (intent.intent_id,)
    ).fetchone()
    if row is None or str(row[0]) != "open":
        raise IntentVerificationError("intent is no longer open")
    payload = _indeterminate_event(outcome, event)
    now = db.utc_now()
    with db.transaction(conn):
        _log(
            conn,
            intent.intent_id,
            "verify_indeterminate",
            json.dumps(payload, sort_keys=True),
            now,
        )
    return VerifyResult(
        intent.intent_id,
        outcome.status,
        outcome.detail,
        outcome.base_rc,
        outcome.current_rc,
        "",
        "",
        outcome.reason,
    )


def _verification_detail(outcome: VerifyOutcome, event: dict[str, object] | None) -> str:
    if event is not None:
        derived = event
    elif outcome.event is not None:
        derived = outcome.event
    else:
        derived = _event_for(outcome)
    if outcome.failed_scope_sha:
        merged = dict(derived) if isinstance(derived, dict) else {}
        merged["failed_scope_sha"] = outcome.failed_scope_sha
        derived = merged
    event_detail = json.dumps(derived, sort_keys=True) if derived is not None else outcome.detail
    return event_detail


def _finish(
    conn: sqlite3.Connection,
    intent: Intent,
    outcome: VerifyOutcome,
    *,
    event: dict[str, object] | None = None,
) -> VerifyResult:
    if outcome.status == INDETERMINATE:
        return _record_event_only(conn, intent, outcome, event=event)
    now = db.utc_now()
    base_sha = "" if outcome.proof is None else outcome.proof.base_sha
    scope_hash = "" if outcome.proof is None else outcome.proof.scope_sha
    action = "verify_error" if outcome.status in {"invalid", "error"} else outcome.status
    event_detail = _verification_detail(outcome, event)
    with db.transaction(conn):
        if outcome.status not in {"invalid", "error"}:
            updated = conn.execute(
                "UPDATE change_intents SET status = ?, verified_at = ?, detail = ?,"
                " base_sha = ?, scope_sha = ?"
                " WHERE intent_id = ? AND status = 'open'",
                (
                    outcome.status,
                    now,
                    outcome.detail,
                    base_sha,
                    scope_hash,
                    intent.intent_id,
                ),
            )
            if updated.rowcount != 1:
                raise IntentVerificationError("intent is no longer open")
        _log(conn, intent.intent_id, action, event_detail, now)
    return VerifyResult(
        intent.intent_id,
        outcome.status,
        outcome.detail,
        outcome.base_rc,
        outcome.current_rc,
        base_sha,
        scope_hash,
        outcome.reason,
    )


def _finish_error(
    conn: sqlite3.Connection,
    intent: Intent,
    error: ConfigError | GitError,
) -> VerifyResult:
    return _finish(
        conn,
        intent,
        VerifyOutcome("error", error.detail, reason=error.reason),
    )


def _rev_parse(repo: Path, ref: str) -> str:
    result = _git(repo, "rev-parse", ref)
    if result.returncode != 0:
        raise GitError("git_ref_invalid", f"cannot resolve base {ref}: {result.stderr.strip()}")
    return result.stdout.strip()


def _worktree_blob(repo: Path, path: str) -> str:
    result = _git(repo, "hash-object", "--", path)
    if result.returncode == 0:
        return result.stdout.strip()
    if not (repo / path).exists():
        return ""
    raise IntentVerificationError(f"git hash-object failed for {path}: {result.stderr.strip()}")


def _scope_index_entries(repo: Path, scope: Sequence[str]) -> list[tuple[str, str]]:
    result = _git(repo, "ls-files", "-s", "-z", "--", *scope)
    if result.returncode != 0:
        raise IntentVerificationError(f"git ls-files failed: {result.stderr.strip()}")
    entries: list[tuple[str, str]] = []
    for record in result.stdout.split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 2:
            entries.append((path, parts[1]))
    return entries


def _scope_worktree_entries(repo: Path, scope: Sequence[str]) -> list[tuple[str, str]]:
    result = _git(repo, "ls-files", "-co", "--exclude-standard", "-z", "--", *scope)
    if result.returncode != 0:
        raise IntentVerificationError(f"git ls-files failed: {result.stderr.strip()}")
    entries: list[tuple[str, str]] = []
    for path in result.stdout.split("\0"):
        if not path:
            continue
        candidate = repo / path
        if not candidate.exists() and not candidate.is_symlink():
            continue
        entries.append((path, _worktree_blob(repo, path)))
    return entries


def _scope_commit_entries(repo: Path, scope: Sequence[str], commit: str) -> list[tuple[str, str]]:
    result = _git(repo, "ls-tree", "-r", "-z", commit, "--", *scope)
    if result.returncode != 0:
        raise IntentVerificationError(f"git ls-tree failed: {result.stderr.strip()}")
    entries: list[tuple[str, str]] = []
    for record in result.stdout.split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 3:
            entries.append((path, parts[2]))
    return entries


def scope_sha(repo: Path, scope: Sequence[str], *, source: str = "worktree") -> str:
    """Hash every file in scope, sorted by path; index, worktree or commit tree."""
    if source == "index":
        entries = _scope_index_entries(repo, scope)
    elif source == "worktree":
        entries = _scope_worktree_entries(repo, scope)
    elif source.startswith("commit:"):
        entries = _scope_commit_entries(repo, scope, source.removeprefix("commit:"))
    else:
        raise IntentVerificationError(f"unknown scope source: {source}")
    payload = "\n".join(f"{path}:{blob}" for path, blob in sorted(entries))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
