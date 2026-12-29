"""The result shape the reasoning checks hand the judge, and the pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = ["CheckResult", "Status", "ToolMissingError"]


class CheckResult(_CheckResult):
    """This pack's check result: the shared shape; SKIPPED only when Z3 or CLIPS is missing."""

    skip_reasons = ("tool_missing",)
    str_keys = True


class ToolMissingError(RuntimeError):
    """z3-solver or clipspy is not installed (pip install c5t[reason])."""
