"""Check merge scope and independently judged commits."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import cast

from . import db
from .intent_judge import _launcher_source
from .intent_mergeutil import (
    _commit_changed_paths,
    _commit_intent_id,
    _kind_violation,
    _merge_legacy_commits,
    _merge_preconditions,
    _merge_receipt_violation,
    _merge_timeout_s,
)
from .intent_model import _JUDGE_KINDS, GitError, MergeCheckResult, VerifyOutcome
from .intent_paths import _git, current_branch
from .intent_record import _rev_parse, scope_sha
from .intent_scope import _matches
from .intent_store import get_intent


def _merge_judged_violation(
    conn: sqlite3.Connection,
    repo: Path,
    commit: str,
    intent_id: str,
    receipt_base: str,
    main: str,
) -> str | None:
    """Receipt (a)-(d) is only a cheap pre-check; the verdict is a fresh main-judge run.

    A forged receipt therefore buys nothing: a measurement recorded as failed can never
    be accepted, because the merge judge re-measures with the base criteria and the base
    verifier and only then returns a verdict.
    """
    violation = _merge_receipt_violation(conn, repo, commit, intent_id, receipt_base, main)
    if violation is not None:
        return violation
    from .intent import _rejudge_intent

    outcome = _rejudge_intent(repo, get_intent(conn, intent_id), main, commit)
    if outcome.status == "verified":
        return None
    return f"{commit[:8]}: main judge re-execution {outcome.status}: {outcome.detail}"


def _merge_commit_violation(
    conn: sqlite3.Connection, repo: Path, branch: str, commit: str, main: str
) -> str | None:
    intent_id = _commit_intent_id(repo, commit)
    if intent_id is None:
        return f"{commit[:8]}: missing Intent trailer"
    row = conn.execute(
        "SELECT status, branch, scope_json, scope_sha, kind, base_sha"
        " FROM change_intents WHERE intent_id = ?",
        (intent_id,),
    ).fetchone()
    if row is None:
        return f"{commit[:8]}: unknown intent {intent_id}"
    status, row_branch, scope_json, stored_sha, kind, receipt_base = row
    if status != "verified" or row_branch != branch:
        return f"{commit[:8]}: intent {intent_id} is not verified on {branch}"
    kind_error = _kind_violation(kind)
    if kind_error is not None:
        return f"{commit[:8]}: {kind_error}"
    if kind in _JUDGE_KINDS:
        violation = _merge_judged_violation(conn, repo, commit, intent_id, str(receipt_base), main)
        if violation is not None:
            return violation
    return _commit_scope_violation(repo, commit, scope_json, stored_sha)


def _commit_scope_violation(
    repo: Path, commit: str, scope_json: str, stored_sha: str
) -> str | None:
    scope = list(json.loads(str(scope_json)))
    if scope_sha(repo, scope, source=f"commit:{commit}") != stored_sha:
        return f"{commit[:8]}: content differs from verified scope"
    outside = [
        path
        for path in _commit_changed_paths(repo, commit)
        if not any(_matches(path, entry) for entry in scope)
    ]
    if outside:
        return f"{commit[:8]}: paths outside intent scope: {', '.join(outside)}"
    return None


def _merge_check_local(
    conn: sqlite3.Connection, *, repo: Path, base: str, legacy_before: str | None
) -> MergeCheckResult:
    branch = current_branch(repo)
    base_sha = _rev_parse(repo, base)
    if branch == base:
        return MergeCheckResult(False, "current branch is the merge base")
    blocked = _merge_preconditions(conn, repo, branch, base_sha)
    if blocked is not None:
        return blocked
    commits = _git(repo, "rev-list", "--reverse", f"{base_sha}..HEAD")
    if commits.returncode != 0:
        raise GitError("git_range_failed", commits.stderr.strip())
    legacy = _merge_legacy_commits(repo, legacy_before)
    violations = [
        violation
        for commit in commits.stdout.split()
        if commit not in legacy
        for violation in [_merge_commit_violation(conn, repo, branch, commit, base_sha)]
        if violation is not None
    ]
    if violations:
        return MergeCheckResult(False, "commit check failed", tuple(violations))
    return MergeCheckResult(True, "commits covered by verified intents")


def judge_merge_check(request: dict[str, object]) -> dict[str, object]:
    """Merge judge entry: the launcher runs this from the tip of main, never from the branch."""
    try:
        legacy = request.get("legacy_before")
        conn = db.connect(Path(str(request["db"])))
        try:
            result = _merge_check_local(
                conn,
                repo=Path(str(request["repo"])).resolve(),
                base=str(request["base"]),
                legacy_before=None if legacy is None else str(legacy),
            )
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - the launcher receives a verdict
        result = MergeCheckResult(False, f"merge judge failed: {exc}")
    return result.to_dict()


def _merge_check_via_launcher(
    conn: sqlite3.Connection, repo: Path, base: str, legacy_before: str | None
) -> MergeCheckResult:
    launcher = _launcher_source()
    if isinstance(launcher, VerifyOutcome):
        return MergeCheckResult(False, launcher.detail)
    database = conn.execute("PRAGMA database_list").fetchone()
    if database is None or not database[2]:
        return MergeCheckResult(False, "database path unavailable")
    try:
        base_sha = _rev_parse(repo, base)
    except GitError as exc:
        return MergeCheckResult(False, f"base invalid: {exc}")
    count = _git(repo, "rev-list", "--count", f"{base_sha}..HEAD")
    commit_count = int(count.stdout.strip()) if count.returncode == 0 else 1
    timeout_s = _merge_timeout_s(commit_count)
    request = {
        "protocol": 1,
        "op": "merge_check",
        "repo": str(repo.resolve()),
        "db": str(Path(str(database[2])).resolve()),
        "base": base,
        "legacy_before": legacy_before,
        "timeout_s": timeout_s,
    }
    try:
        completed = subprocess.run(  # noqa: S603 - hash-checked launcher, isolated interpreter
            [sys.executable, "-I", "-c", launcher],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            cwd=repo,
            check=False,
            timeout=timeout_s + 30,
        )
        parsed: object = json.loads(completed.stdout)
    except subprocess.TimeoutExpired:
        return MergeCheckResult(False, "merge judge timed out")
    except json.JSONDecodeError:
        return MergeCheckResult(False, "merge judge returned invalid JSON")
    if completed.returncode:
        return MergeCheckResult(False, "merge judge exited unsuccessfully")
    return _merge_response(parsed)


def _merge_response(parsed: object) -> MergeCheckResult:
    payload = cast(dict[str, object], parsed) if isinstance(parsed, dict) else {}
    if not isinstance(payload.get("allowed"), bool):
        detail = payload.get("detail") or "invalid response"
        return MergeCheckResult(False, f"merge judge failed: {detail}")
    violations = payload.get("violations")
    return MergeCheckResult(
        payload["allowed"] is True,
        str(payload.get("detail") or payload.get("reason") or ""),
        tuple(str(item) for item in cast(list[object], violations))
        if isinstance(violations, list)
        else (),
    )


def merge_check(
    conn: sqlite3.Connection,
    *,
    repo: Path,
    base: str = "main",
    legacy_before: str | None = None,
) -> MergeCheckResult:
    """Check every commit after the legacy cutoff against its verified intent.

    When main already carries the trusted launcher, the check runs through it, with the
    judge taken from the tip of main; otherwise (older main) it runs in-process. Each fix
    commit is re-judged (red at the main tip, green in the commit tree); receipts are only a
    pre-check.

    Premise: this runs from the main checkout (the future `c5t merge`). Run from the
    branch it proves nothing, because the branch controls the pinned launcher hash.
    """
    main = _git(repo, "rev-parse", "--verify", "refs/heads/main")
    if main.returncode == 0:
        launcher = _git(
            repo,
            "cat-file",
            "-e",
            f"{main.stdout.strip()}:src/c5t/verification/loop/judge_launcher.py",
        )
        if launcher.returncode == 0:
            return _merge_check_via_launcher(conn, repo, base, legacy_before)
    return _merge_check_local(conn, repo=repo, base=base, legacy_before=legacy_before)
