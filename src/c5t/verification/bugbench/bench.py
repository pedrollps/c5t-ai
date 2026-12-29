"""Judges one worker's diff for one FX-BUG bug, and runs the bench's own selftest.

Order: unknown bug or bad diff: FAIL; same diff as a failed try: FAIL before running; a cheat
(protected path, new skip, swallowed error, pytest check): FAIL; tests time out: INDETERMINATE;
the bug's red tests not all green, or a test that passed before now broken, or the tests changed
during the run: FAIL; criteria not locked: INDETERMINATE; otherwise PASS. The author of the diff
is never the reviewer: pytest and this bench are.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from . import cheats, criteria, diffs, runner, tries, workspace
from .result import CheckResult, InputError, Status

REVIEWER = "pytest via c5t-bugbench"
BENCH = Path(__file__).resolve().parents[0] / "fixtures" / "FX-BUG"


@dataclass(frozen=True)
class Bench:
    """Where the bench lives and which criteria lock the caller holds."""

    root: Path = BENCH
    state: Path | None = None  # where failed tries are remembered
    criteria_lock: str | None = None

    @property
    def project(self) -> Path:
        return self.root / "project"

    def criteria(self) -> criteria.Criteria:
        return criteria.load(self.root / "criteria.toml")


def tests_sha256(project: Path, globs: tuple[str, ...]) -> str:
    """sha256 over every protected file (path and bytes), in path order."""
    digest = hashlib.sha256()
    for path in sorted(p for p in project.rglob("*") if p.is_file()):
        rel = path.relative_to(project).as_posix()
        if "__pycache__" not in rel and any(fnmatch(rel, g) for g in globs):
            digest.update(rel.encode() + b"\0" + path.read_bytes() + b"\0")
    return "sha256:" + digest.hexdigest()


def _judge(red: tuple[str, ...], before: dict[str, str], after: dict[str, str]) -> list[str]:
    still_red = [t for t in red if after.get(t) != "passed"]
    broke = [t for t, s in before.items() if s == "passed" and after.get(t) != "passed"]
    problems = []
    if still_red:
        problems.append(f"still red: {', '.join(still_red)}")
    if broke:
        problems.append(f"broke tests that passed: {', '.join(broke)}")
    return problems


def _fail(
    bench: Bench, bug: str, sha: str, author: str, reason: str, evidence: dict
) -> CheckResult:
    tries.record_failure(bench.state, bug, sha, author, reason)
    return CheckResult(None, "tests", Status.FAIL, evidence, reason)


def _run(bench: Bench, crit: criteria.Criteria, diff: str) -> dict[str, Any]:
    """Apply the diff to a copy, scan it for cheats, run the tests before and after."""
    copy = workspace.copy(bench.project)
    try:
        before_scan, before = cheats.scan(copy), runner.run(copy, crit.timeout_s)
        tests_before = tests_sha256(copy, crit.protected)
        workspace.apply(copy, diff)
        found = cheats.new_cheats(before_scan, cheats.scan(copy))
        if found:
            return {"cheats": found}
        after = runner.run(copy, crit.timeout_s)
        return {
            "before": before,
            "after": after,
            "tests_before": tests_before,
            "tests_after": tests_sha256(copy, crit.protected),
        }
    finally:
        workspace.remove(copy)


def _gate(
    bench: Bench,
    crit: criteria.Criteria,
    bug: str,
    author: str,
    evidence: dict[str, Any],
) -> CheckResult | None:
    """Answers that need no test run: a repeat of a failed diff, or a protected path touched."""
    sha = evidence["diff_sha256"]
    if tries.failed_before(bench.state, bug, sha):
        return CheckResult(
            None,
            "tests",
            Status.FAIL,
            evidence,
            "same diff as a failed try: blocked before running",
        )
    hits = cheats.protected_hits(evidence["touched"], crit.protected)
    if hits:
        return _fail(bench, bug, sha, author, f"cheat: touches protected paths {hits}", evidence)
    return None


def _locked(
    bench: Bench,
    crit: criteria.Criteria,
    red: tuple[str, ...],
    tests: str,
    evidence: dict[str, Any],
) -> CheckResult:
    """Green tests: PASS only when the caller holds the criteria lock."""
    if bench.criteria_lock != crit.sha256:
        why = "criteria not locked" if bench.criteria_lock is None else "criteria changed"
        status = Status.INDETERMINATE if bench.criteria_lock is None else Status.FAIL
        return CheckResult(len(red), "tests", status, evidence, f"tests green, but {why}")
    evidence["reference"] = {"criteria": crit.sha256, "tests": tests}
    return CheckResult(
        len(red),
        "tests",
        Status.PASS,
        evidence,
        "red tests now green, nothing else broken, no cheats",
    )


def check(bench: Bench, bug: str, diff: str, author: str) -> CheckResult:
    """The verdict on `author`'s diff for `bug`."""
    crit = bench.criteria()
    if bug not in crit.bugs:
        raise InputError(f"unknown bug {bug!r}; known: {sorted(crit.bugs)}")
    sha = diffs.sha256(diff)
    evidence: dict[str, Any] = {
        "bug": bug,
        "author": author,
        "reviewer": REVIEWER,
        "diff_sha256": sha,
        "touched": diffs.touched(diff),
        "criteria_sha256": crit.sha256,
    }
    early = _gate(bench, crit, bug, author, evidence)
    if early is not None:
        return early
    try:
        ran = _run(bench, crit, diff)
    except runner.RunError as exc:
        return CheckResult(None, "tests", Status.INDETERMINATE, evidence, str(exc))
    if "cheats" in ran:
        return _fail(bench, bug, sha, author, "cheat: " + "; ".join(ran["cheats"]), evidence)
    red = crit.bugs[bug]
    evidence |= {
        "red": {t: [ran["before"].get(t), ran["after"].get(t)] for t in red},
        "tests_sha256": ran["tests_before"],
    }
    problems = _judge(red, ran["before"], ran["after"])
    if ran["tests_after"] != ran["tests_before"]:
        problems.append("test files changed while the tests ran")
    if problems:
        return _fail(bench, bug, sha, author, "; ".join(problems), evidence)
    return _locked(bench, crit, red, ran["tests_before"], evidence)


def task_text(bench: Bench, bug: str) -> str:
    """What a worker is given: the failing tests and the rules, never the known fix."""
    crit = bench.criteria()
    if bug not in crit.bugs:
        raise InputError(f"unknown bug {bug!r}; known: {sorted(crit.bugs)}")
    tests = "\n".join(f"- {t}" for t in crit.bugs[bug])
    rules = ", ".join(crit.protected)
    return (
        f"FX-BUG {bug}: make these failing tests pass without breaking the others.\n"
        f"{tests}\n\nReturn one unified diff (paths relative to the project root).\n"
        f"Don't touch: {rules}. No skip or xfail, no except that swallows errors, no code "
        "that checks whether pytest is running. The same failed diff sent twice is blocked.\n"
    )
