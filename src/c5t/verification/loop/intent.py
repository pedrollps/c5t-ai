"""ChangeIntent: the F0.4 hypothesis-before-edit gate.

An intent is created before a change, names the exact scope, and is verified
mechanically: fix needs red->green, refactor must not change tests, physics and
performance need a declared metric. The gate blocks edits and commits; it does
not replace review or a presence-backed decision.
"""

from __future__ import annotations

# F0 4A: the code lives in the adjacent intent_*.py modules below and is re-exported
# here, so `intent.X` keeps working. What stays here calls a function the tests
# monkeypatch on this module (or calls such a caller).
# ruff: noqa: F405
# pyright: reportPrivateUsage=false
# D1 retry: scope change for failed-scope guard (2026-12-09)
import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import cast

from . import attest as attest_module
from . import db, verifier
from .intent_fixsteps import *  # noqa: F403
from .intent_hook import *  # noqa: F403
from .intent_judge import *  # noqa: F403
from .intent_lifecycle import *  # noqa: F403
from .intent_merge import _commit_scope_violation as _commit_scope_violation
from .intent_merge import _merge_check_local as _merge_check_local
from .intent_merge import _merge_check_via_launcher as _merge_check_via_launcher
from .intent_merge import _merge_commit_violation as _merge_commit_violation
from .intent_merge import _merge_judged_violation as _merge_judged_violation
from .intent_merge import _merge_response as _merge_response
from .intent_merge import judge_merge_check as judge_merge_check
from .intent_merge import merge_check as merge_check
from .intent_mergeutil import *  # noqa: F403
from .intent_model import *  # noqa: F403
from .intent_paths import *  # noqa: F403
from .intent_probe import *  # noqa: F403
from .intent_record import *  # noqa: F403
from .intent_scope import *  # noqa: F403
from .intent_shell import *  # noqa: F403
from .intent_store import *  # noqa: F403
from .intent_surface import *  # noqa: F403
from .intent_testcheck import *  # noqa: F403
from .intent_waivers import *  # noqa: F403


def _attestation_for_commit(
    repo: Path, intent: Intent, base: str
) -> tuple[dict[str, object] | None, str]:
    attestation, problem = _attestation_for(repo, intent, base)
    if attestation is not None:
        return attestation, problem
    path = _attestation_path(repo, intent.intent_id)
    if not path.exists():
        return None, problem
    try:
        recorded = json.loads(path.read_text(encoding="utf-8"))
        original = _rev_parse(repo, str(recorded.get("base_commit", "")))
    except (OSError, ValueError, AttributeError, GitError):
        return None, problem
    if not original or _git(repo, "merge-base", "--is-ancestor", original, base).returncode != 0:
        return None, problem
    return _attestation_for(repo, intent, original)


def _attestation_commit_check(
    conn: sqlite3.Connection, intent: Intent, *, repo: Path
) -> CheckResult | None:
    """Allow the D1 commit only after the attestation was consumed and matches the index."""
    if not _attestation_consumed(conn, intent.intent_id):
        return None
    base = _rev_parse(repo, "HEAD")
    attestation, problem = _attestation_for_commit(repo, intent, base)
    if attestation is None:
        return CheckResult(False, problem or "attestation missing", intent.intent_id, "")
    paths_problem = _attestation_paths_problem(repo, intent, attestation)
    if paths_problem is not None:
        return CheckResult(False, paths_problem, intent.intent_id, "")
    try:
        attest_module.mark_used(repo, intent.intent_id)
    except (OSError, ValueError) as exc:
        return CheckResult(False, f"attestation could not be consumed: {exc}", intent.intent_id, "")
    return CheckResult(True, f"attestation accepted for {intent.intent_id}", intent.intent_id, "")


def _commit_problem(conn: sqlite3.Connection, intent: Intent, repo: Path) -> CheckResult | None:
    if intent.status == "open":
        attested = _attestation_commit_check(conn, intent, repo=repo)
        if attested is not None:
            return attested
    if intent.status != "verified":
        reason = f"intent {intent.intent_id} is {intent.status}; verify before commit"
        return CheckResult(False, reason, intent.intent_id, "")
    if not intent.scope_sha:
        reason = f"intent {intent.intent_id} has no verified scope hash"
        return CheckResult(False, reason, intent.intent_id, "")
    if _rev_parse(repo, "HEAD") != intent.base_sha:
        reason = f"HEAD moved after verify of {intent.intent_id}"
        return CheckResult(False, reason, intent.intent_id, "")
    return None


def check_staged(conn: sqlite3.Connection, *, repo: Path, branch: str | None = None) -> CheckResult:
    paths = staged_paths(repo)
    if not paths:
        return CheckResult(True, "nothing staged", None, "")
    intent = find_active_intent(conn, branch=branch)
    if intent is None:
        raise IntentNotFound("no open intent")
    branch_problem = _branch_check(intent, branch)
    if branch_problem is not None:
        return branch_problem
    problem = _commit_problem(conn, intent, repo)
    if problem is not None:
        return problem
    for path in paths:
        result = check_path(conn, path, repo=repo, intent_id=intent.intent_id, branch=branch)
        if not result.allowed:
            return result
    current_index = scope_sha(repo, intent.scope, source="index")
    if current_index != intent.scope_sha:
        reason = f"scope changed after verify; run c5t intent reopen --id {intent.intent_id}"
        return CheckResult(False, reason, intent.intent_id, "")
    current_worktree = scope_sha(repo, intent.scope, source="worktree")
    warning = ""
    if current_worktree != intent.scope_sha:
        warning = "; warning: worktree differs from index"
    return CheckResult(
        True,
        f"{len(paths)} staged path(s) in scope{warning}",
        intent.intent_id,
        "",
    )


def resolve_rev(repo: Path, ref: str) -> str:
    """Public wrapper for resolving a git revision."""
    return _rev_parse(repo, ref)


def _attestation_outcome(ctx: _FixContext) -> VerifyOutcome | None:
    """Bind a valid D1 attestation to the context; an invalid one stops the verify."""
    attestation, problem = _attestation_for(ctx.repo, ctx.intent, ctx.base_sha)
    if problem:
        return VerifyOutcome("invalid", problem, reason="attestation_invalid")
    if attestation is not None:
        ctx.attestation = attestation
    return None


def _existing_test_violations(ctx: _FixContext) -> list[dict[str, str]]:
    raw = (
        _test_violations_index(ctx.repo, ctx.base_sha)
        if ctx.judge_mode
        else _test_violations(ctx.repo, ctx.base_sha)
    )
    return [issue for issue in raw if not _is_judge_surface(str(issue.get("path", "")))]


def _waived_violations(
    ctx: _FixContext, violations: list[dict[str, str]]
) -> tuple[list[dict[str, str]], VerifyOutcome | None]:
    """Drop the violations the D1 waiver covers; bind the waiver only if it covers all."""
    waiver, problem = _waiver_for(ctx.repo, ctx.intent)
    if problem:
        return violations, VerifyOutcome("invalid", problem, reason="waiver_invalid")
    if waiver is None:
        return violations, None
    allowed = set(cast(dict[str, object], waiver["allowed_paths"]))
    remaining = [issue for issue in violations if str(issue.get("path", "")) not in allowed]
    if not remaining:
        ctx.waiver = waiver
    return remaining, None


def _step_existing_tests(ctx: _FixContext) -> VerifyOutcome | None:
    if ctx.intent.kind != "fix":
        return None
    invalid = _attestation_outcome(ctx)
    if invalid is not None:
        return invalid
    violations = _existing_test_violations(ctx)
    if not violations:
        return None
    violations, invalid = _waived_violations(ctx, violations)
    if invalid is not None:
        return invalid
    if not violations:
        return None
    return VerifyOutcome(
        "invalid",
        "existing test modified",
        reason="existing_test_modified",
        event={"reason": "existing_test_modified", "violations": violations},
    )


_FIX_STEPS: tuple[Callable[[_FixContext], VerifyOutcome | None], ...] = (
    _step_package,
    _step_dirty_before,
    _step_existing_tests,
    _step_judge_surface,
    _step_base,
    _step_current,
    _judge_payload,
    _judge_modules,
    _judge_base_result,
    _judge_current_result,
    _step_scope,
    _step_dirty_after,
    _judge_pair,
)


def _make_fix_context(
    intent: Intent,
    repo: Path,
    base: str,
    runner: _RUNNER,
    *,
    current_root: Path | None = None,
    judge_mode: bool = False,
) -> _FixContext:
    base_sha = _rev_parse(repo, base)
    source = "index" if judge_mode else "worktree"
    scope_hash = scope_sha(repo, intent.scope, source=source)
    plan = _package_plan(repo, base, current_root=current_root)
    return _FixContext(
        intent,
        repo,
        base,
        runner,
        plan,
        base_sha,
        scope_hash,
        current_root=current_root,
        judge_mode=judge_mode,
    )


def _fix_outcome(ctx: _FixContext) -> VerifyOutcome:
    """Run the red->green steps and return the outcome without persisting anything."""
    try:
        with _probe_source(ctx) as source:
            ctx.probe_source = source
            for step in _FIX_STEPS:
                outcome = step(ctx)
                if outcome is not None:
                    return _surface_verdict(ctx, outcome)
    except BaseProbeMissing as exc:
        return VerifyOutcome(INDETERMINATE, exc.detail, reason=BaseProbeMissing.REASON)
    return _surface_verdict(ctx, _verified_outcome(ctx))


def _run_fix(conn: sqlite3.Connection, ctx: _FixContext) -> VerifyResult:
    outcome = _fix_outcome(ctx)
    if outcome.status == "failed" and not outcome.failed_scope_sha:
        source_name = "index" if ctx.judge_mode else "worktree"
        outcome = replace(
            outcome,
            failed_scope_sha=scope_sha(ctx.repo, ctx.intent.scope, source=source_name),
        )
    return _finish_fix(conn, ctx, outcome)


def _rejudge_fix(repo: Path, target: Intent, main: str, commit: str) -> VerifyOutcome:
    """Merge-time verdict: red at the main tip, green in the commit tree; the receipt is ignored."""
    with _staged_tree(repo, commit) as (tree_root, _tree_sha):
        ctx = _make_fix_context(
            target, repo, main, run_command, current_root=tree_root, judge_mode=True
        )
        return _fix_outcome(ctx)


def _rejudge_intent(repo: Path, target: Intent, main: str, commit: str) -> VerifyOutcome:
    """One dispatch for every kind that has a re-judgment path."""
    if target.kind == "fix":
        return _rejudge_fix(repo, target, main, commit)
    if target.kind in _METRIC_KINDS:
        return _rejudge_metric(repo, target, main, commit)
    return VerifyOutcome("invalid", f"kind {target.kind} has no judge", reason="judge_failed")


def _judge_execute(repo: Path, intent_id: str, base_sha: str, db_path: Path) -> VerifyResult:
    conn = db.connect(db_path)
    try:
        target = get_intent(conn, intent_id)
        if target.kind not in _JUDGE_KINDS or target.status != "open":
            raise IntentVerificationError("judge requires an open fix, physics or perf intent")
        _judge_base_valid(repo, target, base_sha)
        commit = _git(repo, "rev-parse", "--verify", f"{base_sha}^{{commit}}")
        if commit.returncode != 0:
            raise IntentVerificationError(f"invalid base: {base_sha}")
        if target.kind in _METRIC_KINDS:
            return _judge_metric_execute(conn, target, repo, base_sha)
        with _staged_tree(repo) as (staged, staged_tree_sha):
            ctx = _make_fix_context(
                target,
                repo,
                base_sha,
                run_command,
                current_root=staged,
                judge_mode=True,
            )
            judge_hash = _git(repo, "rev-parse", f"{ctx.base_sha}:src/c5t")
            probe_blob = _git(
                repo, "rev-parse", f"{ctx.base_sha}:src/c5t/verification/loop/pytest_probe.py"
            )
            if probe_blob.returncode != 0:
                # D1: no probe in the base is INDETERMINATE, never a reason to use S's probe.
                return _finish(
                    conn,
                    target,
                    VerifyOutcome(
                        INDETERMINATE,
                        "base has no src/c5t/verification/loop/pytest_probe.py "
                        f"at {ctx.base_sha[:8]}",
                        reason=BaseProbeMissing.REASON,
                    ),
                )
            if judge_hash.returncode != 0:
                raise IntentVerificationError("base judge hashes unavailable")
            ctx.judge_meta = {
                "judge_source": "base",
                "judge_hash": judge_hash.stdout.strip(),
                "probe_blob": probe_blob.stdout.strip(),
                "staged_tree_sha": staged_tree_sha,
            }
            return _run_fix(conn, ctx)
    finally:
        conn.close()


def judge_verify(request: dict[str, object]) -> dict[str, object]:
    if request.get("protocol") != 1:
        return _judge_error("unsupported judge protocol", "invalid_protocol")
    try:
        repo = Path(str(request["repo"])).resolve()
        intent_id = str(request["intent_id"])
        base_sha = str(request["base_sha"])
        db_path = Path(str(request["db"]))
    except (KeyError, OSError, ValueError) as exc:
        return _judge_error(f"invalid judge request: {exc}", "invalid_protocol")
    try:
        return _judge_response(_judge_execute(repo, intent_id, base_sha, db_path))
    except Exception as exc:  # noqa: BLE001 - the launcher receives a verdict
        return _judge_error(f"judge failed: {exc}", "judge_failed")


def _verify_refactor(
    conn: sqlite3.Connection,
    intent: Intent,
    repo: Path,
    base: str,
    runner: _RUNNER,
) -> VerifyResult:
    current_rc = _run_tests(intent.tests, repo, runner)
    if current_rc != 0:
        failed_scope = scope_sha(repo, intent.scope, source="worktree")
        return _finish(
            conn,
            intent,
            VerifyOutcome(
                "failed",
                "tests fail in refactor",
                current_rc=current_rc,
                failed_scope_sha=failed_scope,
            ),
        )
    changed = _changed_paths(repo, base)
    touched_tests = [path for path in changed if _is_test_path(path)]
    if touched_tests:
        detail = f"refactor must not change tests: {', '.join(touched_tests)}"
        failed_scope = scope_sha(repo, intent.scope, source="worktree")
        return _finish(
            conn,
            intent,
            VerifyOutcome(
                "failed",
                detail,
                current_rc=current_rc,
                failed_scope_sha=failed_scope,
            ),
        )
    base_sha = _rev_parse(repo, base)
    scope_digest = scope_sha(repo, intent.scope, source="worktree")
    return _finish(
        conn,
        intent,
        VerifyOutcome(
            "verified",
            "tests green; no test changed",
            proof=Proof(base_sha=base_sha, scope_sha=scope_digest),
            current_rc=current_rc,
        ),
    )


def _verify_chore(
    conn: sqlite3.Connection,
    intent: Intent,
    repo: Path,
    base: str,
) -> VerifyResult:
    base_sha = _rev_parse(repo, base)
    scope_digest = scope_sha(repo, intent.scope, source="worktree")
    outcome = VerifyOutcome(
        "verified",
        "chore has no hypothesis",
        proof=Proof(base_sha=base_sha, scope_sha=scope_digest),
        origin_mode="none",
        kind="chore",
    )
    return _finish(conn, intent, outcome)


def _verify_tests_only(
    conn: sqlite3.Connection,
    intent: Intent,
    repo: Path,
    base: str,
    runner: _RUNNER,
) -> VerifyResult:
    base_sha = _rev_parse(repo, base)
    if intent.kind == "feature" and _touches_production(intent.scope):
        changed = _changed_paths(repo, base_sha)
        if not any(_is_test_path(path) for path in changed):
            failed_scope = scope_sha(repo, intent.scope, source="worktree")
            return _finish(
                conn,
                intent,
                VerifyOutcome(
                    "failed",
                    "feature touching production requires a new or modified test",
                    failed_scope_sha=failed_scope,
                ),
            )
    current_rc = _run_tests(intent.tests, repo, runner)
    if current_rc != 0:
        failed_scope = scope_sha(repo, intent.scope, source="worktree")
        return _finish(
            conn,
            intent,
            VerifyOutcome(
                "failed",
                "declared tests fail",
                current_rc=current_rc,
                failed_scope_sha=failed_scope,
            ),
        )
    scope_digest = scope_sha(repo, intent.scope, source="worktree")
    return _finish(
        conn,
        intent,
        VerifyOutcome(
            "verified",
            "declared tests pass",
            proof=Proof(base_sha=base_sha, scope_sha=scope_digest),
            current_rc=current_rc,
        ),
    )


def _verify_metric_target(
    conn: sqlite3.Connection,
    target: Intent,
    repo: Path,
    base: str,
) -> VerifyResult:
    """physics/perf: the base criteria and the base verifier measure the staged tree."""
    base_sha = _rev_parse(repo, base)
    with (
        _staged_tree(repo) as (staged, staged_tree_sha),
        verifier.base_tree(repo, base_sha) as base_root,
    ):
        outcome = _run_metric_verification(target, repo, base_root, staged, base_sha)
    if outcome.status == "verified":
        # The measurement ran on the staged index, so the receipt binds the index content:
        # the commit that carries exactly those bytes re-judges green, any other one does not.
        outcome = _metric_event(repo, base_sha, target.kind, staged_tree_sha, outcome)
        outcome = replace(
            outcome,
            proof=Proof(base_sha=base_sha, scope_sha=scope_sha(repo, target.scope, source="index")),
        )
    if outcome.status == "failed" and not outcome.failed_scope_sha:
        outcome = replace(outcome, failed_scope_sha=scope_sha(repo, target.scope, source="index"))
    return _finish(conn, target, outcome)


def _finish_judge_surface(
    conn: sqlite3.Connection,
    target: Intent,
    repo: Path,
    base_sha: str,
    surface: Sequence[str],
    held: str = "change touches the judge surface",
) -> VerifyResult:
    attestation, attestation_problem = _attestation_for(repo, target, base_sha)
    if attestation_problem:
        return _finish(
            conn,
            target,
            VerifyOutcome("invalid", attestation_problem, reason="attestation_invalid"),
        )
    if attestation is not None:
        _log(
            conn,
            target.intent_id,
            "attestation_consumed",
            json.dumps(
                {
                    "reason": attestation.get("reason", ""),
                    "approved_by": attestation.get("approved_by", ""),
                    "tree_sha": attestation.get("tree_sha", ""),
                    "intent_id": target.intent_id,
                },
                sort_keys=True,
            ),
            db.utc_now(),
        )
    return _finish(
        conn,
        target,
        VerifyOutcome(
            INDETERMINATE,
            f"{held}: " + ", ".join(surface),
            reason="judge_surface_changed",
            judge_surface_changed=True,
            surface_paths=tuple(surface),
            event={"judge_surface_changed": True, "surface_paths": list(surface)},
        ),
    )


def _surface_after_green_tests(
    conn: sqlite3.Connection,
    target: Intent,
    repo: Path,
    base_sha: str,
    surface: Sequence[str],
    runner: _RUNNER,
) -> VerifyResult:
    """A judge-surface change must first pass its declared tests, then waits for the owner."""
    plan = _package_plan(repo, base_sha)
    with _base_probe_source(repo, base_sha) as source:
        results = _run_probe(target.tests, repo, runner, plan.current, plugin_source=source)
    current_rc = next((rc for rc, _ in results if rc), 0 if results else None)
    if current_rc == 0:
        return _finish_judge_surface(conn, target, repo, base_sha, surface)
    return _finish(
        conn,
        target,
        VerifyOutcome(
            "failed",
            f"judge surface changed and the declared test still fails (rc={current_rc})",
            current_rc=current_rc,
            judge_surface_changed=True,
            surface_paths=tuple(surface),
            event={"judge_surface_changed": True, "surface_paths": list(surface)},
        ),
    )


def _non_fix_surface_gate(
    conn: sqlite3.Connection, target: Intent, repo: Path, base: str, runner: _RUNNER
) -> VerifyResult | None:
    """D1 for every kind but fix: a judge-surface change is never verified by an agent.

    Metric kinds are judged on the staged tree, so their diff is the index; the others are
    judged on the worktree. Like fix, the declared tests must pass first; then
    `_finish_judge_surface` consumes a valid attestation, which is what lets
    `check --staged` allow the commit.
    """
    base_sha = _rev_parse(repo, base)
    staged = target.kind in _METRIC_KINDS
    surface = _surface_paths(repo, base_sha, target.tests, judge_mode=staged)
    if not surface:
        return None
    if not _has_base_judge(repo, base_sha):
        return _finish_judge_surface(conn, target, repo, base_sha, surface)
    return _surface_after_green_tests(conn, target, repo, base_sha, surface, runner)


def _verify_fix_target(
    conn: sqlite3.Connection,
    target: Intent,
    repo: Path,
    base: str,
    runner: _RUNNER,
) -> VerifyResult:
    base_sha = _rev_parse(repo, base)
    if _has_base_judge(repo, base_sha):
        surface = _surface_paths(repo, base_sha, target.tests)
        if surface:
            return _surface_after_green_tests(conn, target, repo, base_sha, surface, runner)
        return _run_base_judge(conn, target, repo, base_sha)
    if _has_base_c5t(repo, base_sha) and not _bootstrap_allowed(repo, base_sha):
        return _finish(
            conn,
            target,
            VerifyOutcome(
                "invalid",
                "base lacks judge_entry after the H1a-2 cutoff",
                reason="judge_missing",
            ),
        )
    ctx = _make_fix_context(target, repo, base, runner)
    ctx.judge_meta = {"judge_source": "bootstrap"}
    return _run_fix(conn, ctx)


def _fix_proof_consumed(conn: sqlite3.Connection, target: Intent) -> VerifyResult | None:
    if target.kind != "fix":
        return None
    if _waiver_consumed(conn, target.intent_id):
        return _finish(
            conn,
            target,
            VerifyOutcome(
                "invalid",
                "waiver already consumed for this intent",
                reason="waiver_consumed",
            ),
        )
    if _attestation_consumed(conn, target.intent_id):
        return _finish(
            conn,
            target,
            VerifyOutcome(
                "invalid",
                "attestation already consumed for this intent",
                reason="attestation_consumed",
            ),
        )
    return None


def _require_open_branch(target: Intent, branch: str | None) -> None:
    if target.status != "open":
        raise IntentVerificationError(f"intent is {target.status}, not open")
    if branch is not None and (branch == "" or target.branch != branch):
        raise IntentVerificationError(f"intent branch does not match {branch!r}")


def verify_intent(
    conn: sqlite3.Connection,
    intent_id: str,
    *,
    repo: Path,
    base: str = "HEAD",
    runner: _RUNNER = run_command,
    branch: str | None = None,
) -> VerifyResult:
    """Verify an open intent; only open intents can be verified."""
    target = get_intent(conn, intent_id)
    _require_open_branch(target, branch)
    consumed = _fix_proof_consumed(conn, target)
    if consumed is not None:
        return consumed
    failed_scope = _failed_scope_unchanged(conn, target, repo)
    if failed_scope:
        return _finish(
            conn,
            target,
            VerifyOutcome(
                "failed",
                "failed scope unchanged; change the scope before verifying",
                failed_scope_sha=failed_scope,
            ),
        )
    try:
        findings = _antigaming_findings(repo, _rev_parse(repo, base))
    except GitError as error:
        return _finish_error(conn, target, error)
    result = _registered(target.kind, repo, base, _verify_by_kind(conn, target, repo, base, runner))
    # A signed fix whose proof passed reads "attestation cannot yield PASS" and stays open.
    passed = result.status == "verified" or result.reason == "attestation_false_pass"
    if not passed or not findings:
        return result
    # Choice A (13/12): an anti-gaming finding is held for the owner's signature, never refused.
    if result.status == "verified":
        reopen_intent(conn, target.intent_id, reason="anti-gaming findings: held for signature")
    held = get_intent(conn, target.intent_id)
    return _finish_judge_surface(
        conn, held, repo, _rev_parse(repo, base), findings, ANTIGAMING_HELD
    )


def _verify_by_kind(
    conn: sqlite3.Connection, target: Intent, repo: Path, base: str, runner: _RUNNER
) -> VerifyResult:
    try:
        if target.kind == "fix":
            return _verify_fix_target(conn, target, repo, base, runner)
        gated = _non_fix_surface_gate(conn, target, repo, base, runner)
        if gated is not None:
            return gated
        if target.kind == "refactor":
            return _verify_refactor(conn, target, repo, base, runner)
        if target.kind == "feature":
            return _verify_tests_only(conn, target, repo, base, runner)
        if target.kind == "chore":
            return _verify_chore(conn, target, repo, base)
        if target.kind in _METRIC_KINDS:
            return _verify_metric_target(conn, target, repo, base)
    except (ConfigError, GitError) as error:
        return _finish_error(conn, target, error)
    if target.kind == "spike":
        return _finish(
            conn,
            target,
            VerifyOutcome("verified", "spike verified; never authorizes merge"),
        )
    raise IntentVerificationError(f"{target.kind} metric verification is F2")
