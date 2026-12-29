"""Shared pieces for building a CheckResult."""

from __future__ import annotations

from typing import Any

from c5t.verification.packs.firmware.result import CheckResult, Status


def input_error(exc: Exception, evidence: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(None, "", Status.FAIL, evidence or {}, f"bad input: {exc}")


def tool_missing(exc: Exception, optional: bool, evidence: dict[str, Any]) -> CheckResult:
    if optional:
        return CheckResult(None, "", Status.SKIPPED, evidence, f"tool_missing: {exc}")
    return CheckResult(None, "", Status.FAIL, evidence, f"tool_missing: {exc} (not optional)")
