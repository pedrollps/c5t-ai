"""Merge-check preconditions and receipt checks.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import json
import sqlite3
from pathlib import Path
from typing import cast

from . import judge_launcher
from .intent_judge import (
    _bootstrap_allowed,
)
from .intent_model import (
    MERGEABLE_KINDS,
    GitError,
    MergeCheckResult,
)
from .intent_paths import (
    _git,
)

__all__ = [
    "_commit_changed_paths",
    "_commit_intent_id",
    "_kind_violation",
    "_merge_legacy_commits",
    "_merge_preconditions",
    "_merge_receipt_violation",
    "_merge_timeout_s",
    "_receipt_base_tree_violation",
    "_receipt_source_violation",
    "_verified_receipt",
]


def _merge_preconditions(
    conn: sqlite3.Connection, repo: Path, branch: str, base_sha: str
) -> MergeCheckResult | None:
    status = _git(repo, "status", "--porcelain")
    if status.returncode != 0:
        raise GitError("git_status_failed", status.stderr.strip())
    if status.stdout.strip():
        return MergeCheckResult(False, "worktree is not clean")
    count = _git(repo, "rev-list", "--count", f"{base_sha}..HEAD")
    if count.returncode != 0:
        raise GitError("git_range_failed", count.stderr.strip())
    if int(count.stdout.strip() or "0") == 0:
        return MergeCheckResult(False, "no commits in merge range")
    open_row = conn.execute(
        "SELECT COUNT(*) FROM change_intents WHERE status = 'open' AND branch = ?",
        (branch,),
    ).fetchone()
    if int(open_row[0]) > 0:
        return MergeCheckResult(False, "open intent on current branch")
    latest = conn.execute(
        "SELECT status, kind FROM change_intents"
        " WHERE branch = ? AND status NOT IN ('canceled', 'superseded')"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (branch,),
    ).fetchone()
    if latest is None or latest[0] == "failed" or latest[1] == "spike":
        return MergeCheckResult(False, "latest intent is failed, spike or missing")
    return None


def _commit_intent_id(repo: Path, commit: str) -> str | None:
    result = _git(repo, "show", "-s", "--format=%B", commit)
    if result.returncode != 0:
        raise GitError("git_show_failed", result.stderr.strip())
    for line in reversed(result.stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("Intent:"):
            return stripped.split(":", 1)[1].strip() or None
    return None


def _commit_changed_paths(repo: Path, commit: str) -> list[str]:
    result = _git(repo, "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", commit)
    if result.returncode != 0:
        raise GitError("git_diff_tree_failed", result.stderr.strip())
    return [path for path in result.stdout.split("\0") if path]


def _verified_receipt(conn: sqlite3.Connection, intent_id: str) -> dict[str, object] | None:
    row = conn.execute(
        "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = 'verified'"
        " ORDER BY event_id DESC LIMIT 1",
        (intent_id,),
    ).fetchone()
    try:
        parsed = None if row is None else json.loads(str(row[0]))
    except json.JSONDecodeError:
        return None
    return cast(dict[str, object], parsed) if isinstance(parsed, dict) else None


def _merge_receipt_violation(
    conn: sqlite3.Connection, repo: Path, commit: str, intent_id: str, receipt_base: str, main: str
) -> str | None:
    """Fix receipts: base judge, judge hash, base == main tip and tree == commit tree."""
    receipt = _verified_receipt(conn, intent_id)
    if receipt is None:
        return f"{commit[:8]}: verified receipt missing"
    violation = _receipt_source_violation(repo, receipt, receipt_base)
    if violation is None:
        violation = _receipt_base_tree_violation(repo, receipt, receipt_base, main, commit)
    return None if violation is None else f"{commit[:8]}: {violation}"


def _receipt_source_violation(
    repo: Path, receipt: dict[str, object], receipt_base: str
) -> str | None:
    source = receipt.get("judge_source")
    if source == "bootstrap" and not _bootstrap_allowed(repo, receipt_base):
        return "bootstrap receipt after the H1a-2 cutoff"
    judge_hash = _git(repo, "rev-parse", f"{receipt_base}:src/c5t")
    if source != "base" or judge_hash.returncode != 0:
        return "receipt was not issued by the base judge"
    if receipt.get("judge_hash") != judge_hash.stdout.strip():
        return "receipt judge_hash differs from the base judge"
    return None


def _receipt_base_tree_violation(
    repo: Path, receipt: dict[str, object], receipt_base: str, main: str, commit: str
) -> str | None:
    if receipt_base != main:
        return "receipt base is not the main tip; rebase and verify again"
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}")
    if tree.returncode != 0 or receipt.get("staged_tree_sha") != tree.stdout.strip():
        return "commit tree differs from receipt staged_tree_sha"
    return None


def _merge_timeout_s(commit_count: int) -> int:
    """Allow one judge run per commit plus the merge script itself; cap at one hour."""
    return min(3600, max(judge_launcher.JUDGE_TIMEOUT_S + 60, 180 * (commit_count + 1)))


def _kind_violation(kind: str) -> str | None:
    if kind in MERGEABLE_KINDS:
        return None
    return f"kind {kind} is not mergeable"


def _merge_legacy_commits(repo: Path, legacy_before: str | None) -> set[str]:
    if legacy_before is None:
        return set()
    result = _git(repo, "rev-list", legacy_before)
    if result.returncode != 0:
        raise GitError("git_legacy_failed", result.stderr.strip())
    return set(result.stdout.split())
