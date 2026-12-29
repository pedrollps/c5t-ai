"""Lets a worker propose a Lean proof for a locked claim; Lean, not a model, accepts or refuses it.

The worker gets the claim's proof file with the theorem's proof replaced by `sorry` (the
locked statement and definitions stay as they are) and sends back a whole file. Accepted only
when nothing forbidden is in it, the statement and definitions still hash to the lock, Lean
compiles it with no sorry, and the theorem uses only the three allowed axioms. The proposal is
never written into the proofs folder: adopting it is a separate step with the owner's OK.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import axioms, backends, receipts, registry, scan, toolchain
from .claimcheck import ClaimReport, judge_run
from .hashing import text_sha256
from .result import (
    BadInputError,
    LeanTimeoutError,
    LeanToolError,
    Status,
    ToolMissingError,
)

REVIEWER = "lean-kernel"
NEXT_TOP_LEVEL = re.compile(r"\n+(?=\S)")
RULES = (
    "Replace only the `sorry` with a proof. Keep every other line of the statement and every "
    "definition exactly as given; you may add helper lemmas above the theorem. No sorry, admit, "
    "axiom, new notation, new instances, metaprogramming or imports other than Mathlib."
)


@dataclass
class ProposalResult:
    claim_id: str
    status: Status
    reason: str
    author: str
    proposal_sha256: str
    evidence: dict[str, Any] = field(default_factory=dict)
    receipt: dict[str, Any] | None = None


def _proof_bounds(src: str, short_name: str) -> tuple[int, int]:
    """Start and end of the theorem's proof (after its top-level `:=`) in the raw text."""
    head = src.find(f"theorem {short_name}")
    if head < 0:
        raise BadInputError(f"theorem {short_name} not found in the proof file")
    depth = 0
    for i in range(head, len(src)):
        ch = src[i]
        depth += ch in "([{⟨"
        depth -= ch in ")]}⟩"
        if depth == 0 and src.startswith(":=", i):
            after = NEXT_TOP_LEVEL.search(src, i)
            return i + 2, after.start() if after else len(src)
    raise BadInputError(f"theorem {short_name} has no ':='")


def skeleton(claim: registry.Claim, project: Path) -> str:
    """The proof file the worker starts from: statement kept, proof replaced by sorry."""
    src = (project / claim.file).read_text("utf-8")
    start, end = _proof_bounds(src, claim.theorem.rpartition(".")[2])
    return src[:start] + " by\n  sorry" + src[end:]


def task_text(claim: registry.Claim, project: Path) -> str:
    """What the worker is asked to do, with the claim, its limit and the file to finish."""
    return (
        f"Prove the locked claim {claim.claim_id} in Lean 4 with Mathlib.\n\n"
        f"Claim: {claim.claim}\nLimit: {claim.limit or '-'}\n\nRules: {RULES}\n\n"
        f"Send back the whole file {claim.file}:\n\n```lean\n{skeleton(claim, project)}```\n"
    )


def _precheck(claim: registry.Claim, proposed: str) -> ClaimReport:
    rep = ClaimReport(claim, source=proposed, evidence={"theorem": claim.theorem})
    found = scan.problems(proposed)
    if found:
        rep.settle(Status.FAIL, "forbidden in the proposal: " + "; ".join(found))
        return rep
    try:
        rep.evidence["statement_sha256"] = registry.statement_hash(claim, proposed)
    except BadInputError as exc:
        rep.settle(Status.FAIL, f"statement not found in the proposal: {exc}")
        return rep
    rep.evidence["lock"] = claim.lock or None
    if not claim.lock:
        rep.settle(Status.INDETERMINATE, "no locked statement hash (no reference)")
    elif rep.evidence["statement_sha256"] != claim.lock:
        rep.settle(Status.FAIL, "the proposal changed the locked statement or a definition")
    return rep


def _run(rep: ClaimReport, project: Path, backend_name: str, timeout_s: float) -> str:
    """Run Lean on the proposal; returns the Lean version ('' when it did not run)."""
    try:
        backend = backends.select(backend_name)
        source = f"{rep.source.rstrip()}\n\n{axioms.query(rep.claim.theorem)}\n"
        run = backend.run(project, source, timeout_s)
    except ToolMissingError as exc:
        rep.settle(Status.SKIPPED, f"tool_missing: {exc}")
        return ""
    except (LeanTimeoutError, LeanToolError) as exc:
        rep.settle(Status.INDETERMINATE, str(exc))
        return ""
    judge_run(rep, run)
    return run.lean_version


def check(
    claim: registry.Claim,
    proposed: str,
    author: str,
    project: Path,
    backend: str = "auto",
    timeout_s: float = 1800.0,
) -> ProposalResult:
    if not author or author == REVIEWER:
        raise BadInputError("the proposal needs an author other than the Lean kernel")
    digest = text_sha256(proposed)
    rep = _precheck(claim, proposed)
    version = _run(rep, project, backend, timeout_s) if rep.status is None else ""
    status = rep.status or Status.INDETERMINATE
    hashes = {
        "input": digest,
        "criterion": claim.lock or "",
        "toolchain": toolchain.toolchain_hash(project),
    }
    tool = receipts.tool_version(project, version, backend)
    receipt = receipts.build(claim, status, hashes, tool, backend)
    receipt["proposal"] = {"author": author, "reviewer": REVIEWER, "sha256": digest}
    return ProposalResult(claim.claim_id, status, rep.reason, author, digest, rep.evidence, receipt)
