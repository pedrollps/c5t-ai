"""Proofs, metrics and launching the base judge.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast

# D1 retry: scope change for failed-scope guard (2026-12-09)
from c5t.core.git import run_git
from c5t.core.process import run_tool

from . import db, judge_launcher, verifier
from .intent_lifecycle import (
    _log,
)
from .intent_model import (
    INDETERMINATE,
    JUDGE_CUTOFF_SHA,
    LAUNCHER_SHA256,
    Intent,
    IntentVerificationError,
    Proof,
    VerifyOutcome,
    VerifyResult,
    _FixContext,
)
from .intent_paths import (
    _base_probe_source,
    _git,
)
from .intent_record import (
    _event_for,
    _finish,
    scope_sha,
)
from .intent_store import (
    _latest_event_value,
)

__all__ = [
    "_attestation_proof",
    "_bootstrap_allowed",
    "_event_count",
    "_failed_scope_unchanged",
    "_finish_fix",
    "_finish_proof",
    "_has_base_c5t",
    "_has_base_judge",
    "_judge_base_valid",
    "_judge_error",
    "_judge_metric_execute",
    "_judge_request",
    "_judge_response",
    "_launch_judge",
    "_launcher_source",
    "_metric_event",
    "_metric_outcome",
    "_payload_result",
    "_probe_source",
    "_rejudge_metric",
    "_run_base_judge",
    "_run_metric_verification",
    "_staged_tree",
    "_unpersisted_outcome",
    "_waiver_proof",
]


def _attestation_proof(
    conn: sqlite3.Connection, ctx: _FixContext, outcome: VerifyOutcome
) -> VerifyResult | None:
    if ctx.attestation is None:
        return None
    if outcome.status == "verified":
        return _finish(
            conn,
            ctx.intent,
            VerifyOutcome(
                "invalid",
                "attestation cannot yield PASS",
                reason="attestation_false_pass",
            ),
        )
    if outcome.status == INDETERMINATE and outcome.reason == "judge_surface_changed":
        _log(
            conn,
            ctx.intent.intent_id,
            "attestation_consumed",
            json.dumps(
                {
                    "reason": ctx.attestation.get("reason", ""),
                    "approved_by": ctx.attestation.get("approved_by", ""),
                    "tree_sha": ctx.attestation.get("tree_sha", ""),
                    "intent_id": ctx.intent.intent_id,
                },
                sort_keys=True,
            ),
            db.utc_now(),
        )
    return None


def _waiver_proof(
    conn: sqlite3.Connection, ctx: _FixContext, outcome: VerifyOutcome
) -> VerifyResult | None:
    if ctx.waiver is None:
        return None
    if outcome.status == "verified":
        return _finish(
            conn,
            ctx.intent,
            VerifyOutcome("invalid", "waiver cannot yield PASS", reason="waiver_false_pass"),
        )
    if outcome.status == INDETERMINATE and outcome.reason == "judge_surface_changed":
        _log(
            conn,
            ctx.intent.intent_id,
            "waiver_consumed",
            json.dumps(
                {
                    "adr": "ADR-0037",
                    "reason": ctx.waiver.get("reason", ""),
                    "approved_by": ctx.waiver.get("approved_by", []),
                    "intent_id": ctx.intent.intent_id,
                    "paths": sorted(cast(dict[str, object], ctx.waiver["allowed_paths"])),
                },
                sort_keys=True,
            ),
            db.utc_now(),
        )
    return None


def _finish_proof(
    conn: sqlite3.Connection, ctx: _FixContext, outcome: VerifyOutcome
) -> VerifyResult | None:
    proof = _attestation_proof(conn, ctx, outcome)
    if proof is not None:
        return proof
    return _waiver_proof(conn, ctx, outcome)


def _finish_fix(conn: sqlite3.Connection, ctx: _FixContext, outcome: VerifyOutcome) -> VerifyResult:
    proof = _finish_proof(conn, ctx, outcome)
    if proof is not None:
        return proof
    if not ctx.judge_meta or outcome.status == INDETERMINATE:
        return _finish(conn, ctx.intent, outcome)
    event = outcome.event if outcome.event is not None else _event_for(outcome)
    merged = {} if event is None else dict(event)
    merged.update(ctx.judge_meta)
    return _finish(conn, ctx.intent, outcome, event=merged)


@contextmanager
def _probe_source(ctx: _FixContext) -> Generator[Path, None, None]:
    """The base probe. S's probe is judge surface and is never used.

    The single legacy case is a base with no ``c5t`` package at all: there is no judge
    to protect, and the receipt that run produces (`judge_source=bootstrap`) is refused by
    merge after the H1a-2 cutoff. A base that HAS c5t but lacks the probe cannot be
    judged and becomes INDETERMINATE `base_probe_missing`.
    """
    if not _has_base_c5t(ctx.repo, ctx.base_sha):
        yield Path(__file__).with_name("pytest_probe.py")
        return
    with _base_probe_source(ctx.repo, ctx.base_sha) as source:
        yield source


def _rejudge_metric(repo: Path, target: Intent, main: str, commit: str) -> VerifyOutcome:
    """Merge-time verdict for physics/perf: base criteria, branch artifacts, base verifier."""
    with (
        verifier.base_tree(repo, main) as base_root,
        _staged_tree(repo, commit) as (tree_root, tree_sha),
    ):
        outcome = _run_metric_verification(target, repo, base_root, tree_root, main)
        event = dict(outcome.event or {})
        event["judge_source"] = "base"
        event["staged_tree_sha"] = tree_sha
        event["kind"] = target.kind
        return replace(outcome, event=event)


def _has_base_judge(repo: Path, base_sha: str) -> bool:
    result = _git(repo, "cat-file", "-e", f"{base_sha}:src/c5t/verification/loop/judge_entry.py")
    return result.returncode == 0


def _has_base_c5t(repo: Path, base_sha: str) -> bool:
    return any(
        _git(repo, "cat-file", "-e", f"{base_sha}:{tree}").returncode == 0
        for tree in ("src/c5t", "c5t")
    )


def _bootstrap_allowed(repo: Path, base_sha: str) -> bool:
    result = _git(repo, "merge-base", "--is-ancestor", base_sha, JUDGE_CUTOFF_SHA)
    return result.returncode == 0


@contextmanager
def _staged_tree(repo: Path, commit: str | None = None) -> Generator[tuple[Path, str], None, None]:
    """Materialize the index (or, with `commit`, that commit's tree) and use it as the index."""
    git_index = _git(repo, "rev-parse", "--git-path", "index")
    if git_index.returncode != 0:
        raise IntentVerificationError(f"git index unavailable: {git_index.stderr.strip()}")
    with tempfile.TemporaryDirectory(prefix="c5t-staged-", ignore_cleanup_errors=True) as raw:
        root = Path(raw)
        staged = root / "tree"
        staged.mkdir()
        index = root / "index"
        index_source = Path(git_index.stdout.strip())
        if not index_source.is_absolute():
            index_source = repo / index_source
        env = dict(os.environ)
        env["GIT_INDEX_FILE"] = str(index)
        if commit is None:
            shutil.copy2(index_source, index)
        else:
            read = _git(repo, "read-tree", commit, env=env)
            if read.returncode != 0:
                raise IntentVerificationError(f"read-tree failed: {read.stderr.strip()}")
        old_index = os.environ.get("GIT_INDEX_FILE")
        checkout = run_git(
            ["checkout-index", "-a", f"--prefix={staged.as_posix()}/"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if checkout.returncode != 0:
            raise IntentVerificationError(f"checkout-index failed: {checkout.stderr.strip()}")
        tree = run_git(
            ["write-tree"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if tree.returncode != 0:
            raise IntentVerificationError(f"write-tree failed: {tree.stderr.strip()}")
        os.environ["GIT_INDEX_FILE"] = str(index)
        try:
            yield staged, tree.stdout.strip()
        finally:
            if old_index is None:
                os.environ.pop("GIT_INDEX_FILE", None)
            else:
                os.environ["GIT_INDEX_FILE"] = old_index


def _judge_request(repo: Path, intent_id: str, base_sha: str, db_path: Path) -> dict[str, object]:
    return {
        "protocol": 1,
        "repo": str(repo.resolve()),
        "intent_id": intent_id,
        "base_sha": base_sha,
        "db": str(db_path.resolve()),
    }


def _launcher_source() -> str | VerifyOutcome:
    """Read the installed launcher once and run exactly the bytes whose hash we checked."""
    path = judge_launcher.judge_home() / judge_launcher.LAUNCHER_NAME
    try:
        data = path.read_bytes()
    except OSError:
        return VerifyOutcome(
            "invalid", f"judge launcher not installed: {path}", reason="launcher_missing"
        )
    if hashlib.sha256(data).hexdigest() != LAUNCHER_SHA256:
        return VerifyOutcome(
            "invalid", "judge launcher hash mismatch", reason="launcher_hash_mismatch"
        )
    return data.decode("utf-8")


def _run_base_judge(
    conn: sqlite3.Connection, target: Intent, repo: Path, base_sha: str
) -> VerifyResult:
    database = conn.execute("PRAGMA database_list").fetchone()
    if database is None or not database[2]:
        return _finish(
            conn,
            target,
            VerifyOutcome("invalid", "database path unavailable", reason="judge_failed"),
        )
    launcher = _launcher_source()
    if isinstance(launcher, VerifyOutcome):
        return _finish(conn, target, launcher)
    before_events = _event_count(conn, target.intent_id)
    request = _judge_request(repo, target.intent_id, base_sha, Path(str(database[2])))
    payload = _launch_judge(repo, request, launcher)
    if isinstance(payload, VerifyOutcome):
        return _finish(conn, target, payload)
    if _event_count(conn, target.intent_id) == before_events:
        return _finish(conn, target, _unpersisted_outcome(payload))
    return _payload_result(target.intent_id, base_sha, payload)


def _event_count(conn: sqlite3.Connection, intent_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM change_intent_events WHERE intent_id = ?", (intent_id,)
    ).fetchone()
    return int(row[0])


def _launch_judge(
    repo: Path, request: dict[str, object], launcher: str
) -> dict[str, object] | VerifyOutcome:
    """Run the pinned launcher; return the judge payload or the invalid outcome."""
    try:
        completed = run_tool(
            [sys.executable, "-I", "-c", launcher],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            cwd=repo,
            check=False,
            timeout=judge_launcher.JUDGE_TIMEOUT_S + 60,
        )
    except subprocess.TimeoutExpired:
        return VerifyOutcome("invalid", "base judge timed out", reason="judge_timeout")
    try:
        parsed: object = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return VerifyOutcome("invalid", "base judge returned invalid JSON", reason="judge_failed")
    if not isinstance(parsed, dict):
        return VerifyOutcome(
            "invalid", "base judge returned invalid response", reason="judge_failed"
        )
    return cast(dict[str, object], parsed)


def _unpersisted_outcome(payload: dict[str, object]) -> VerifyOutcome:
    """No event was written: keep a launcher rejection's reason, else judge_not_persisted."""
    if payload.get("status") == "invalid" and payload.get("reason"):
        return VerifyOutcome(
            "invalid", str(payload.get("detail") or ""), reason=str(payload["reason"])
        )
    return VerifyOutcome(
        "invalid", "base judge did not persist a verdict", reason="judge_not_persisted"
    )


def _payload_result(intent_id: str, base_sha: str, payload: dict[str, object]) -> VerifyResult:
    base_rc = payload.get("base_rc")
    current_rc = payload.get("current_rc")
    return VerifyResult(
        intent_id,
        str(payload.get("status") or "invalid"),
        str(payload.get("detail") or ""),
        base_rc if isinstance(base_rc, int) else None,
        current_rc if isinstance(current_rc, int) else None,
        str(payload.get("base_sha") or base_sha),
        str(payload.get("scope_sha") or ""),
        str(payload.get("reason") or ""),
    )


def _judge_error(detail: str, reason: str) -> dict[str, object]:
    return {
        "protocol": 1,
        "status": "invalid",
        "detail": detail,
        "reason": reason,
        "judge_source": "base",
    }


def _judge_response(result: VerifyResult) -> dict[str, object]:
    return {
        "protocol": 1,
        "status": result.status,
        "detail": result.detail,
        "reason": result.reason,
        "base_sha": result.base_sha,
        "scope_sha": result.scope_sha,
        "base_rc": result.base_returncode,
        "current_rc": result.current_returncode,
        "judge_source": "base",
    }


def _judge_base_valid(repo: Path, target: Intent, base_sha: str) -> None:
    """Same rule as the launcher: merge-base(HEAD, main or a trusted branch), plus the DB base."""
    main = _git(repo, "rev-parse", "--verify", "refs/heads/main")
    head = _git(repo, "rev-parse", "--verify", "HEAD")
    if main.returncode != 0 or head.returncode != 0:
        raise IntentVerificationError("base_unverifiable: main or HEAD is missing")
    if base_sha not in judge_launcher.trusted_merge_bases(repo, head.stdout.strip()):
        raise IntentVerificationError(
            "base_unverifiable: base is not the merge-base of HEAD and main or a trusted branch"
        )
    if target.base_sha and target.base_sha != base_sha:
        raise IntentVerificationError("base_unverifiable: base differs from the intent base")


def _metric_outcome(receipt: verifier.Receipt) -> VerifyOutcome:
    """Metric verdict: the core's aggregate decides; every INDETERMINATE is reported."""
    event = receipt.to_event()
    if receipt.aggregate != verifier.PASS:
        failed = [
            str(entry["criterion_id"])
            for entry in receipt.entries
            if entry["verdict"] != verifier.PASS
        ]
        reasons = sorted(
            {
                str(entry["reason"])
                for entry in receipt.entries
                if entry["verdict"] != verifier.PASS and entry["reason"]
            }
        )
        detail = "verifier aggregate FAIL"
        if failed:
            detail += f": {', '.join(failed)}"
        if reasons:
            detail += f" ({', '.join(reasons)})"
        return VerifyOutcome("failed", detail, reason="verifier_failed", event=event)
    return VerifyOutcome(
        "verified",
        f"{len(receipt.entries)} criteria PASS",
        reason="",
        event=event,
    )


def _metric_event(
    repo: Path, base_sha: str, kind: str, staged_tree_sha: str, outcome: VerifyOutcome
) -> VerifyOutcome:
    """Receipt shape the merge pre-check reads: base judge source, hash and staged tree."""
    judge_hash = _git(repo, "rev-parse", f"{base_sha}:src/c5t")
    event = dict(outcome.event or {})
    event["judge_source"] = "base"
    event["staged_tree_sha"] = staged_tree_sha
    event["kind"] = kind
    if judge_hash.returncode == 0:
        event["judge_hash"] = judge_hash.stdout.strip()
    return replace(outcome, event=event, proof=Proof(base_sha=base_sha))


def _run_metric_verification(
    target: Intent, repo: Path, base_root: Path, artifacts_root: Path, base_sha: str
) -> VerifyOutcome:
    """Criteria and the verifier come from the base; artifacts from S. Never from the branch."""
    try:
        criteria = verifier.load_criteria(repo, base_sha)
    except verifier.VerifierError as exc:
        return VerifyOutcome(
            "invalid", f"criteria unavailable on the base: {exc.detail}", reason=exc.reason
        )
    if not criteria.criteria:
        return _metric_outcome(verifier.Receipt(criteria.sha256, verifier.FAIL, ()))
    return _metric_outcome(
        verifier.run(criteria, base_root=base_root, artifacts_root=artifacts_root)
    )


def _judge_metric_execute(
    conn: sqlite3.Connection, target: Intent, repo: Path, base_sha: str
) -> VerifyResult:
    """physics/perf: measure the staged tree against the base criteria, then persist."""
    with (
        verifier.base_tree(repo, base_sha) as base_root,
        _staged_tree(repo) as (staged, staged_tree_sha),
    ):
        outcome = _run_metric_verification(target, repo, base_root, staged, base_sha)
        if outcome.status == "verified":
            outcome = _metric_event(repo, base_sha, target.kind, staged_tree_sha, outcome)
            outcome = replace(
                outcome,
                proof=Proof(
                    base_sha=base_sha,
                    scope_sha=scope_sha(repo, target.scope, source="index"),
                ),
            )
        return _finish(conn, target, outcome)


def _failed_scope_unchanged(conn: sqlite3.Connection, target: Intent, repo: Path) -> str:
    failed_scope = _latest_event_value(conn, target.intent_id, "reopened", "failed_scope_sha")
    if not failed_scope:
        return ""
    worktree = scope_sha(repo, target.scope, source="worktree")
    index = scope_sha(repo, target.scope, source="index")
    return failed_scope if failed_scope == worktree == index else ""
