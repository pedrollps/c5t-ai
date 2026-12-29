"""Lists the pack's checks by id and runs them: lean.statements (no Lean) and lean.theorem.

Rules (plan section 7, Camada 3):
- a statement that differs from its lock, a forbidden word, a compile error, a sorry or
  an axiom outside propext, Classical.choice and Quot.sound: FAIL;
- no locked hash for a claim: INDETERMINATE (no reference);
- Lean, lake or LeanInteract missing: SKIPPED when optional, otherwise INDETERMINATE;
- Lean times out, its runner fails or it gives no axiom report: INDETERMINATE;
- bad input: FAIL, reason ``bad input: ...``.
The overall status is the worst claim's. A pack never promotes a verdict (rule 17).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from . import axioms, backends, receipts, toolchain
from .claimcheck import ClaimReport, judge_run, precheck
from .hashing import bytes_sha256, file_sha256
from .request import Request, parse
from .result import (
    BadInputError,
    CheckResult,
    LeanTimeoutError,
    LeanToolError,
    Status,
    ToolMissingError,
    worst,
)

Check = Callable[[Mapping[str, Any], Path], CheckResult]
UNIT = "claims"


def _reference(req: Request) -> dict[str, Any]:
    return {
        "kind": "locked statements (stand-in for Base B)",
        "registry": str(req.registry_path),
        "registry_sha256": file_sha256(req.registry_path),
    }


def _summary(reports: list[ClaimReport], status: Status) -> str:
    """One line: the count that passed, or the first claim with the worst status and why."""
    if status is Status.PASS:
        return f"{len(reports)}/{len(reports)} claims PASS"
    rep = next(r for r in reports if (r.status or Status.INDETERMINATE) is status)
    return f"{rep.reason or 'not judged'} (claim {rep.claim.claim_id})"


def _finish(req: Request, reports: list[ClaimReport], extra: dict[str, Any]) -> CheckResult:
    statuses = [r.status or Status.INDETERMINATE for r in reports]
    status = worst(statuses)
    passed = sum(s is Status.PASS for s in statuses)
    evidence = {"claims": {r.claim.claim_id: _claim_evidence(r) for r in reports}, **extra}
    evidence["reference"] = _reference(req)
    return CheckResult(float(passed), UNIT, status, evidence, _summary(reports, status))


def _claim_evidence(rep: ClaimReport) -> dict[str, Any]:
    status = rep.status or Status.INDETERMINATE
    return {**rep.evidence, "status": status.value, "reason": rep.reason or "not judged"}


def _bad_input(exc: Exception) -> CheckResult:
    return CheckResult(None, "", Status.FAIL, {}, f"bad input: {exc}")


def check_statements(data: Mapping[str, Any], base: Path) -> CheckResult:
    """Statements unchanged and no forbidden words, without running Lean (fast, for the gate)."""
    try:
        req = parse(data, base)
    except BadInputError as exc:
        return _bad_input(exc)
    reports = [precheck(c, req.project) for c in req.claims]
    for rep in reports:
        if rep.status is None:
            rep.settle(Status.PASS, "statement matches its lock; nothing forbidden")
    return _finish(req, reports, {"lean_run": False})


def _tool_missing(reports: list[ClaimReport], exc: Exception, optional: bool) -> None:
    status = Status.SKIPPED if optional else Status.INDETERMINATE
    note = "" if optional else " (not optional; plan: missing toolchain = INDETERMINATE)"
    for rep in reports:
        rep.settle(status, f"tool_missing: {exc}{note}")


def _source_with_queries(reports: list[ClaimReport]) -> str:
    queries = "\n".join(axioms.query(r.claim.theorem) for r in reports)
    return f"{reports[0].source.rstrip()}\n\n{queries}\n"


def _run_file(backend, req: Request, reports: list[ClaimReport]) -> str:
    """Run Lean once on a proof file with the axiom queries appended; returns the Lean version."""
    try:
        run = backend.run(req.project, _source_with_queries(reports), req.timeout_s)
    except (LeanTimeoutError, LeanToolError) as exc:
        for rep in reports:
            rep.settle(Status.INDETERMINATE, str(exc))
        return ""
    for rep in reports:
        judge_run(rep, run)
    return run.lean_version


def _run_lean(req: Request, todo: list[ClaimReport]) -> tuple[str, str]:
    """Run Lean on every file that has claims left; returns (backend name, Lean version)."""
    try:
        backend = backends.select(req.backend)
    except ToolMissingError as exc:
        _tool_missing(todo, exc, req.optional)
        return req.backend, ""
    by_file: dict[str, list[ClaimReport]] = {}
    for rep in todo:
        by_file.setdefault(rep.claim.file, []).append(rep)
    version = ""
    for group in by_file.values():
        try:
            version = _run_file(backend, req, group) or version
        except ToolMissingError as exc:
            _tool_missing(group, exc, req.optional)
    return backend.name, version


def _receipts(req: Request, reports: list[ClaimReport], backend: str, version: str) -> list:
    tool = receipts.tool_version(req.project, version, backend)
    tc_hash = toolchain.toolchain_hash(req.project)
    out = []
    for rep in reports:
        hashes = {
            "input": rep.evidence.get("file_sha256") or _empty_hash(),
            "criterion": rep.claim.lock or _empty_hash(),
            "toolchain": tc_hash,
        }
        status = rep.status or Status.INDETERMINATE
        out.append(receipts.build(rep.claim, status, hashes, tool, backend))
    return out


def _empty_hash() -> str:
    return bytes_sha256(b"")


def check_theorem(data: Mapping[str, Any], base: Path) -> CheckResult:
    """Prove each claim with Lean and check its statement lock and its axioms."""
    try:
        req = parse(data, base)
    except BadInputError as exc:
        return _bad_input(exc)
    reports = [precheck(c, req.project) for c in req.claims]
    todo = [r for r in reports if r.status is None]
    backend, version = _run_lean(req, todo) if todo else (req.backend, "")
    extra = {
        "lean_run": bool(todo),
        "toolchain": {
            "lean_pin": toolchain.lean_pin(req.project),
            "lean_version": version or None,
            "mathlib_rev": toolchain.mathlib_rev(req.project),
            "toolchain_sha256": toolchain.toolchain_hash(req.project),
            "backend": backend,
            "allowed_axioms": sorted(axioms.ALLOWED),
        },
        "receipts": _receipts(req, reports, backend, version),
    }
    return _finish(req, reports, extra)


CHECKS: dict[str, Check] = {
    "lean.statements": check_statements,
    "lean.theorem": check_theorem,
}
