"""Build CheckResults for the newer checks: input errors, missing tools and plain verdicts."""

from __future__ import annotations

from typing import Any

from c5t.verification.packs.model.result import CheckResult, Status, ToolMissingError


def result(
    value: float | None, unit: str, status: Status, evidence: dict[str, Any], reason: str
) -> CheckResult:
    """A CheckResult; PASS must carry evidence['reference'] (the judge's rule)."""
    return CheckResult(value=value, unit=unit, status=status, evidence=evidence, reason=reason)


def input_error(exc: Exception) -> CheckResult:
    """Bad input is FAIL, with the error named."""
    return result(None, "", Status.FAIL, {"error": type(exc).__name__}, f"bad input: {exc}")


def run_error(exc: Exception, optional: bool) -> CheckResult:
    """Missing tool: SKIPPED when optional, else FAIL. A model that broke: FAIL."""
    evidence = {"error": type(exc).__name__}
    if isinstance(exc, ToolMissingError):
        status = Status.SKIPPED if optional else Status.FAIL
        return result(None, "", status, evidence, f"tool missing: {exc}")
    return result(None, "", Status.FAIL, evidence, f"model did not run: {exc}")
