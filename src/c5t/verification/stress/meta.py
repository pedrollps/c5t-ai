"""The meta-check: swap every known-bad and mutant tool for an always-PASS fake; each is caught."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from c5t.verification.stress.cases import Case
from c5t.verification.stress.run import CaseResult, run_case
from c5t.verification.stress.verdict import Status

FAKE = (
    "{python}",
    "-c",
    "import json; print(json.dumps({'status': 'PASS', 'reason': 'always-PASS fake', "
    "'evidence': {'reference': 'none'}}))",
)
STAGES = ("known_bad", "mutant")


def eligible(cases: list[Case]) -> list[Case]:
    """Cases a fake that always says PASS must fail: bad-input stages that never expect PASS."""
    return [c for c in cases if c.stage in STAGES and Status.PASS not in c.expect]


def run_meta(cases: list[Case], root: Path, runner: Callable = run_case) -> dict:
    """Run the eligible cases against the fake; every one must come out FAIL (caught)."""
    picked = eligible(cases)
    results: list[CaseResult] = [
        runner(replace(c, cmd=FAKE, fault="none", needs=(), repeat=1), root) for c in picked
    ]
    missed = [r.id for r in results if r.outcome is not Status.FAIL]
    tools = sorted({c.tool for c in picked})
    covered = sorted(
        {c.tool for c, r in zip(picked, results, strict=True) if r.outcome is Status.FAIL}
    )
    verdict = Status.PASS if picked and not missed else Status.FAIL
    return {
        "verdict": str(verdict),
        "cases": len(picked),
        "missed": missed,
        "tools": tools,
        "tools_that_catch_it": covered,
    }
