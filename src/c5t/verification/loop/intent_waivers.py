"""Harness failures, waivers and attestations.

Split out of intent.py (F0 4A, no behaviour change); intent.py re-exports every name here.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

# D1 retry: scope change for failed-scope guard (2026-12-09)
import hashlib
import json
import re
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Final, cast

from . import attest as attest_module
from .intent_model import (
    INDETERMINATE,
    Intent,
    VerifyOutcome,
    _FixContext,
)
from .intent_paths import (
    _git,
    staged_paths,
)
from .intent_scope import (
    _matches,
)

__all__ = [
    "_HARNESS_FAILURES",
    "_attestation_consumed",
    "_attestation_extra_problem",
    "_attestation_for",
    "_attestation_path",
    "_attestation_paths_problem",
    "_harness_failure",
    "_same_commit",
    "_surface_verdict",
    "_waiver_binding",
    "_waiver_consumed",
    "_waiver_for",
    "_waiver_hash_problem",
    "_waiver_path",
]


def _attestation_paths_problem(
    repo: Path, intent: Intent, attestation: dict[str, object]
) -> str | None:
    """Return the first staged path the signed attestation or the intent does not cover."""
    allowed = attestation.get("allowed_paths")
    for path in staged_paths(repo):
        if isinstance(allowed, list) and path in allowed:
            continue
        if not any(_matches(path, entry) for entry in intent.scope):
            return f"attestation does not cover staged path {path}"
    return None


# Failures that describe the harness, not the change: with a surface edit they prove nothing.
# Everything else is a real FAIL and keeps its status (only `failed` is a real FAIL).
_HARNESS_FAILURES: Final[tuple[str, ...]] = (
    "no passed nodeid",
    "collection error",
    "no call failure",
    "setup/teardown failure",
    "import/name error",
    "probe exitstatus does not match",
    "did not produce a probe report",
    "reported failures but exited zero",
    "no tests executed",
)


def _harness_failure(detail: str) -> bool:
    return any(marker in detail for marker in _HARNESS_FAILURES)


def _surface_verdict(ctx: _FixContext, outcome: VerifyOutcome) -> VerifyOutcome:
    """A judge-surface change can never yield PASS.

    * `verified` becomes INDETERMINATE: S changed what judges it, so the PASS is not evidence.
    * a harness-shaped `failed` (no passed nodeid, collection error, skipped test) becomes
      INDETERMINATE too: S manipulated pytest, so the failure is not a statement about S.
    * a real `failed` (the test genuinely still fails, dirty worktree, scope drift) stays
      FAIL: `failed` is reserved for a real failure, and the flag rides along.
    """
    if not ctx.surface_paths:
        return outcome
    detail = "change touches the judge surface: " + ", ".join(ctx.surface_paths)
    becomes_indeterminate = outcome.status == "verified" or (
        outcome.status == "failed" and _harness_failure(outcome.detail)
    )
    if not becomes_indeterminate:
        return replace(
            outcome,
            judge_surface_changed=True,
            surface_paths=ctx.surface_paths,
            surface_skipped=ctx.surface_skipped,
        )
    return replace(
        outcome,
        status=INDETERMINATE,
        detail=detail if outcome.status == "verified" else f"{detail}: {outcome.detail}",
        reason="judge_surface_changed",
        judge_surface_changed=True,
        surface_paths=ctx.surface_paths,
        surface_skipped=ctx.surface_skipped,
        proof=None,
        origins=None,
        origin_mode="",
    )


def _waiver_path(repo: Path) -> Path:
    return repo / ".c5t" / "waivers" / "ADR-0037.json"


def _waiver_binding(waiver: dict[str, object], target: Intent) -> str:
    if waiver.get("adr") != "ADR-0037":
        return "waiver ADR mismatch"
    if waiver.get("branch") != target.branch or waiver.get("kind") != target.kind:
        return "waiver branch/kind mismatch"
    if waiver.get("intent_id") != target.intent_id:
        return "waiver intent mismatch"
    approved = waiver.get("approved_by")
    if not isinstance(approved, list) or not {"Owner", "Agent"}.issubset(
        {str(item) for item in cast(list[object], approved)}
    ):
        return "waiver approvers missing"
    return ""


def _waiver_hash_problem(repo: Path, allowed: dict[str, object]) -> str:
    for rel, expected in allowed.items():
        if not isinstance(expected, str):
            return "waiver path malformed"
        candidate = repo / rel
        if not candidate.is_file():
            return f"waiver hash mismatch: {rel}"
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != expected:
            return f"waiver hash mismatch: {rel}"
    return ""


def _waiver_for(repo: Path, target: Intent) -> tuple[dict[str, object] | None, str]:
    """Load the one-shot D1 waiver and bind it to this intent, branch and blobs."""
    path = _waiver_path(repo)
    if not path.is_file():
        return None, ""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, "waiver malformed"
    if not isinstance(raw, dict):
        return None, "waiver malformed"
    waiver = cast(dict[str, object], raw)
    if waiver.get("status") == "consumed":
        return None, ""  # archived record of a spent waiver: it waives nothing any more
    problem = _waiver_binding(waiver, target)
    if problem:
        return None, problem
    allowed = waiver.get("allowed_paths")
    if not isinstance(allowed, dict) or not allowed:
        return None, "waiver paths missing"
    problem = _waiver_hash_problem(repo, cast(dict[str, object], allowed))
    if problem:
        return None, problem
    return waiver, ""


def _waiver_consumed(conn: sqlite3.Connection, intent_id: str) -> bool:
    row = conn.execute(
        (
            "SELECT 1 FROM change_intent_events WHERE intent_id = ? AND action = "
            "'waiver_consumed' LIMIT 1"
        ),
        (intent_id,),
    ).fetchone()
    return row is not None


def _attestation_path(repo: Path, intent_id: str) -> Path:
    return repo / ".c5t" / "attestations" / f"{intent_id}.json"


def _attestation_extra_problem(att: dict[str, object]) -> str:
    if att.get("exit_code") != 0:
        return "attestation judge did not pass"
    allowed = att.get("allowed_paths", [])
    if not isinstance(allowed, list):
        return "attestation allowed_paths invalid"
    paths = cast(list[object], allowed)
    if any(attest_module.forbidden_path(str(path)) for path in paths):
        return "attestation allowed_paths invalid"
    return ""


def _same_commit(repo: Path, recorded: object, base_sha: str) -> bool:
    """Full-SHA comparison; the record must name a commit by hex id, never a moving ref."""
    if not isinstance(recorded, str) or not re.fullmatch(r"[0-9a-f]{7,40}", recorded):
        return False
    shas = [
        _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        for ref in (recorded, base_sha)
    ]
    return all(sha.returncode == 0 for sha in shas) and shas[0].stdout == shas[1].stdout


def _read_attestation(repo: Path, target: Intent) -> tuple[dict[str, object] | None, str]:
    path = _attestation_path(repo, target.intent_id)
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None, ""
    except ValueError:
        return None, "attestation malformed"
    if not isinstance(raw, dict):
        return None, "attestation malformed"
    if not attest_module.verify_record(cast(dict[str, object], raw)):
        return None, "attestation mac invalid"
    att = cast(dict[str, object], raw)
    return att, ""


def _attestation_for(
    repo: Path, target: Intent, base_sha: str
) -> tuple[dict[str, object] | None, str]:
    """Load the one-shot D1 attestation bound to this intent and staged tree."""
    att, error = _read_attestation(repo, target)
    if att is None:
        return None, error
    if attest_module.is_used(att):
        return None, "attestation already used"
    if att.get("intent_id") != target.intent_id:
        return None, "attestation intent mismatch"
    if not _same_commit(repo, att.get("base_commit"), base_sha):
        return None, "attestation base mismatch"
    approved = att.get("approved_by")
    if not isinstance(approved, str) or not approved.strip():
        return None, "attestation approver missing"
    tree = _git(repo, "write-tree")
    if tree.returncode != 0:
        return None, "attestation tree unavailable"
    if att.get("tree_sha") != tree.stdout.strip():
        return None, "attestation tree mismatch"
    problem = _attestation_extra_problem(att)
    if problem:
        return None, problem
    return att, ""


def _attestation_consumed(conn: sqlite3.Connection, intent_id: str) -> bool:
    row = conn.execute(
        (
            "SELECT 1 FROM change_intent_events WHERE intent_id = ? AND action = "
            "'attestation_consumed' LIMIT 1"
        ),
        (intent_id,),
    ).fetchone()
    return row is not None
