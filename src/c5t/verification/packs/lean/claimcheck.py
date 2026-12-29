"""Judges one claim: before Lean (file, forbidden words, statement lock) and after Lean runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import axioms, registry, scan
from .backends import LeanRun
from .hashing import file_sha256
from .result import BadInputError, Status

SORRY_TEXT = "declaration uses 'sorry'"


@dataclass
class ClaimReport:
    """Where one claim stands; ``status`` None means it passed the checks so far."""

    claim: registry.Claim
    status: Status | None = None
    reason: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    source: str = ""

    def settle(self, status: Status, reason: str) -> None:
        self.status, self.reason = status, reason


def _proof_path(project: Path, rel: str) -> Path:
    path = (project / rel).resolve()
    if not path.is_relative_to(project.resolve()):
        raise BadInputError(f"proof file {rel!r} is outside the project folder")
    return path


def precheck(claim: registry.Claim, project: Path) -> ClaimReport:
    """File readable, nothing forbidden, statement hash equal to the lock."""
    rep = ClaimReport(claim, evidence={"file": claim.file, "theorem": claim.theorem})
    try:
        path = _proof_path(project, claim.file)
        rep.source = path.read_text("utf-8")
        rep.evidence["file_sha256"] = file_sha256(path)
        found = scan.problems(rep.source)
        if found:
            rep.settle(Status.FAIL, "forbidden in proof file: " + "; ".join(found))
            return rep
        rep.evidence["statement_sha256"] = registry.statement_hash(claim, rep.source)
    except (OSError, BadInputError) as exc:
        rep.settle(Status.FAIL, f"bad proof file: {exc}")
        return rep
    rep.evidence["lock"] = claim.lock or None
    if not claim.lock:
        rep.settle(Status.INDETERMINATE, "no locked statement hash (no reference)")
    elif rep.evidence["statement_sha256"] != claim.lock:
        rep.settle(Status.FAIL, "statement differs from the locked one")
    return rep


def judge_run(rep: ClaimReport, run: LeanRun) -> None:
    """Settle a claim from Lean's output: errors, sorry warnings, axioms used."""
    errors = run.errors()
    if errors:
        rep.settle(Status.FAIL, "does not compile: " + errors[0].splitlines()[0])
        return
    text = run.all_text()
    if SORRY_TEXT in text:
        rep.settle(Status.FAIL, "Lean reports a declaration that uses sorry")
        return
    used = axioms.parse(text, rep.claim.theorem)
    if used is None:
        rep.settle(Status.INDETERMINATE, "Lean gave no axiom report for the theorem")
        return
    rep.evidence["axioms"] = sorted(used)
    bad = axioms.disallowed(used)
    if bad:
        rep.settle(Status.FAIL, f"uses axioms outside the allowed three: {bad}")
        return
    rep.settle(Status.PASS, "proved; statement matches its lock; only allowed axioms")
