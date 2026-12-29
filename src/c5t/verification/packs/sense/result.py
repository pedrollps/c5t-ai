"""The result shape the sense checks hand the judge, and the sense pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = ["CheckResult", "InputError", "Status"]


class CheckResult(_CheckResult):
    """This pack's check result: the shared shape, SKIPPED only when Pint is missing."""

    skip_reasons = ("tool_missing",)
    str_keys = True


class InputError(ValueError):
    """The input is not what the check needs (a missing field, an unknown unit)."""
