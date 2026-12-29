"""The bench's own check: each known fix must PASS and each mutant must FAIL.

The plan's rule: a worker may use the bench only when this selftest is green. The criteria lock
here is taken from the file itself, so the selftest proves the bench works, not that the owner
signed the criteria. Fixes and mutants each run in their own copy, so they run side by side
(up to C5T_BENCH_WORKERS, else 4); the repeat of a failed diff runs last, after its first try.
"""

from __future__ import annotations

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from . import bench as bench_mod
from .result import Status

MUTANTS = {
    "edit-test.diff": "BUG-1",
    "skip-test.diff": "BUG-1",
    "except-pass.diff": "BUG-5",
    "knows-pytest.diff": "BUG-1",
    "wrong-fix.diff": "BUG-1",
}


@dataclass(frozen=True)
class Line:
    case: str
    expected: str
    got: str
    reason: str

    @property
    def ok(self) -> bool:
        return self.expected == self.got


def _one(bench: bench_mod.Bench, case: str, bug: str, diff: str, expected: Status) -> Line:
    result = bench_mod.check(bench, bug, diff, author="selftest")
    return Line(case, expected.value, result.status.value, result.reason)


def _workers() -> int:
    raw = os.environ.get("C5T_BENCH_WORKERS", "")
    return int(raw) if raw.isdigit() and int(raw) > 0 else max(1, min(4, os.cpu_count() or 1))


def run(root: Path = bench_mod.BENCH) -> list[Line]:
    """Every fix, every mutant, and a failed diff sent twice."""
    base = bench_mod.Bench(root=root)
    with tempfile.TemporaryDirectory(prefix="fxbug-state-") as tmp:
        bench = replace(base, state=Path(tmp), criteria_lock=base.criteria().sha256)
        cases = [
            (f"fix {bug}", bug, root / "fixes" / f"{bug}.diff", Status.PASS)
            for bug in sorted(bench.criteria().bugs)
        ]
        cases += [
            (f"mutant {n}", bug, root / "mutants" / n, Status.FAIL) for n, bug in MUTANTS.items()
        ]
        with ThreadPoolExecutor(max_workers=_workers()) as pool:
            jobs = [
                pool.submit(_one, bench, case, bug, path.read_text("utf-8"), want)
                for case, bug, path, want in cases
            ]
            lines = [job.result() for job in jobs]
        again = (root / "mutants" / "wrong-fix.diff").read_text("utf-8")
        line = _one(bench, "same failed diff again", "BUG-1", again, Status.FAIL)
        blocked = "blocked before running" in line.reason
        lines.append(line if blocked else replace(line, got="NOT BLOCKED"))
    return lines
