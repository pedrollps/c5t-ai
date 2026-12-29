"""Runs the cases stage by stage in a fixed order and gives the one overall verdict."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from c5t.verification.stress.cases import STAGES, Case
from c5t.verification.stress.run import CaseResult, run_case
from c5t.verification.stress.verdict import Status

PROFILES = {
    "quick": ("selftest", "known_bad", "mutant", "plumbing", "repeat", "redteam_replay"),
    "full": STAGES,
}
STOP_ON_FAIL = frozenset({"selftest"})


def run_all(
    cases: list[Case], root: Path, profile: str, runner: Callable = run_case
) -> list[CaseResult]:
    """Run the profile's stages in order; a failed selftest stops the run (rest is moot)."""
    results: list[CaseResult] = []
    for stage in PROFILES[profile]:
        stage_results = [runner(c, root) for c in cases if c.stage == stage]
        results.extend(stage_results)
        if stage in STOP_ON_FAIL and any(r.outcome is Status.FAIL for r in stage_results):
            break
    return results


def overall(results: list[CaseResult], profile: str) -> Status:
    """FAIL if any case failed; INDETERMINATE if a profile stage ran nothing or was skipped;
    PASS only when every stage of the profile ran and every case behaved."""
    if any(r.outcome is not Status.PASS and r.outcome is not Status.SKIPPED for r in results):
        return Status.FAIL
    for stage in PROFILES[profile]:
        ran = [r for r in results if r.stage == stage]
        if not ran or any(r.outcome is Status.SKIPPED for r in ran):
            return Status.INDETERMINATE
    return Status.PASS
