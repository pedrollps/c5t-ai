"""Whether a path is in the active intent's scope.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import sqlite3
from pathlib import Path

from .intent_model import (
    CheckResult,
    IntentNotFound,
    IntentScopeError,
)
from .intent_paths import (
    _branch_check,
    _path_key,
)
from .intent_regression import REGRESSION_LIST, _list_only_grew
from .intent_store import (
    find_open_intent,
    get_intent,
)

__all__ = [
    "_matches",
    "check_path",
    "relative_path",
]


def relative_path(raw: str | Path, repo: Path) -> str:
    path = Path(raw)
    root = repo.resolve()
    if not path.is_absolute():
        path = root / path
    try:
        relative = path.resolve().relative_to(root)
    except ValueError as exc:
        raise IntentScopeError(f"path outside repository: {raw}") from exc
    return _path_key(str(relative))


def _matches(path: str, scope_entry: str) -> bool:
    path = _path_key(path)
    entry = _path_key(scope_entry)
    return path == entry or path.startswith(f"{entry}/")


def check_path(
    conn: sqlite3.Connection,
    raw_path: str,
    *,
    repo: Path,
    intent_id: str | None = None,
    branch: str | None = None,
) -> CheckResult:
    """Return whether one path is inside the active intent scope."""
    intent = get_intent(conn, intent_id) if intent_id else find_open_intent(conn, branch=branch)
    if intent is None:
        raise IntentNotFound("no open intent")
    branch_problem = _branch_check(intent, branch)
    if branch_problem is not None:
        return branch_problem
    path = relative_path(raw_path, repo)
    if path.startswith(".git/") or path == ".git":
        raise IntentScopeError("git internals are never editable")
    allowed = any(_matches(path, entry) for entry in intent.scope)
    # The regression list may grow under any intent; losing an entry needs the scope.
    allowed = allowed or (path == REGRESSION_LIST and _list_only_grew(repo))
    reason = "in scope" if allowed else f"outside scope of {intent.intent_id}"
    return CheckResult(allowed, reason, intent.intent_id, path)
