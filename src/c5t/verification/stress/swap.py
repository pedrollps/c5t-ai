"""Swap bench (plan rule 18): swapping a part counts only if the same cases give the same verdicts.

A sides file names the two setups, for example scikit-fem against FEniCSx, or pdfLaTeX against
Tectonic. Each side is a set of environment variables (the tool paths the packs read, such as
C5T_NGSPICE) and, optionally, another Python (C5T_STRESS_PYTHON) whose libraries differ. The
same cases run on both sides; every case must give the same verdict on both.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from c5t.verification.stress.cases import Case
from c5t.verification.stress.run import run_case
from c5t.verification.stress.verdict import Status


def load_sides(path: Path) -> list[dict]:
    """Exactly two sides, each with a name and an env table (python is optional)."""
    sides = tomllib.loads(path.read_text("utf-8")).get("side", [])
    if len(sides) != 2 or any("name" not in s for s in sides):
        raise ValueError("a sides file needs exactly two [[side]] tables, each with a name")
    return sides


@contextmanager
def _env(side: dict) -> Iterator[None]:
    change = {k: str(v) for k, v in (side.get("env") or {}).items()}
    if side.get("python"):
        change["C5T_STRESS_PYTHON"] = str(side["python"])
    before = {k: os.environ.get(k) for k in change}
    os.environ.update(change)
    try:
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _verdicts(cases: list[Case], root: Path, side: dict) -> dict[str, str]:
    with _env(side):
        return {case.id: (run_case(case, root).observed or ["none"])[0] for case in cases}


def _decide(cases: list[Case], differ: list[str], unrun: list[str]) -> tuple[Status, str]:
    if not cases:
        return Status.INDETERMINATE, "no cases to compare"
    if differ:
        return Status.FAIL, "verdicts differ: " + ", ".join(differ)
    if unrun:
        return Status.INDETERMINATE, "no verdict on one side: " + ", ".join(unrun)
    return Status.PASS, f"all {len(cases)} cases give the same verdict on both sides"


def compare(cases: list[Case], root: Path, sides: list[dict]) -> dict:
    """Run every case on both sides and say whether the swap keeps every verdict."""
    a, b = (_verdicts(cases, root, side) for side in sides)
    rows = [{"case": c.id, sides[0]["name"]: a[c.id], sides[1]["name"]: b[c.id]} for c in cases]
    differ = [c.id for c in cases if a[c.id] != b[c.id]]
    unrun = [c.id for c in cases if "none" in (a[c.id], b[c.id])]
    verdict, why = _decide(cases, differ, unrun)
    return {
        "verdict": str(verdict),
        "reason": why,
        "sides": [s["name"] for s in sides],
        "cases": rows,
    }
