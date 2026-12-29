"""Shared pieces for building a CheckResult."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from c5t.verification.packs.optimization.result import CheckResult, Status


def tolerance(data: Mapping[str, Any] | None, abs_default: float, rel_default: float):
    data = dict(data or {})
    unknown = set(data) - {"abs_tol", "rel_tol"}
    if unknown:
        raise ValueError(f"unknown tolerance keys: {sorted(unknown)}")
    abs_tol = float(data.get("abs_tol", abs_default))
    rel_tol = float(data.get("rel_tol", rel_default))
    if abs_tol < 0 or rel_tol < 0 or abs_tol + rel_tol == 0:
        raise ValueError("tolerances must be non-negative and not both zero")
    return abs_tol, rel_tol


def within(value: float, target: float, abs_tol: float, rel_tol: float) -> bool:
    return abs(value - target) <= abs_tol + rel_tol * abs(target)


def merge_params(
    defaults: Mapping[str, float], given: Mapping[str, Any] | None
) -> dict[str, float]:
    given = dict(given or {})
    unknown = set(given) - set(defaults)
    if unknown:
        raise ValueError(f"unknown parameters: {sorted(unknown)}; known: {sorted(defaults)}")
    return {k: float(given.get(k, v)) for k, v in defaults.items()}


def stability(first_ok: bool, tight_ok: bool) -> tuple[Status, str]:
    """Verdict from the run at the requested settings and at tightened settings."""
    if first_ok and tight_ok:
        return (
            Status.PASS,
            "within tolerance of the exact answer at the requested and tightened settings",
        )
    if not first_ok and not tight_ok:
        return Status.FAIL, "beyond the tolerance from the exact answer"
    return Status.INDETERMINATE, "verdict changed when the solver was tightened"


def input_error(exc: Exception, evidence: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(None, "", Status.FAIL, evidence or {}, f"bad input: {exc}")


def tool_missing(exc: Exception, optional: bool, evidence: dict[str, Any]) -> CheckResult:
    if optional:
        return CheckResult(None, "", Status.SKIPPED, evidence, f"{exc} (optional = true)")
    return CheckResult(None, "", Status.FAIL, evidence, f"{exc} (not optional)")
