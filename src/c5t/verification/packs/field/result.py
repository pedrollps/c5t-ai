"""The result shape the field checks hand the judge, and the field pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status
from c5t.core.check_result import json_safe as _json_safe

__all__ = [
    "SKIP_REASONS",
    "CapStoppedError",
    "CheckResult",
    "InputError",
    "Status",
    "ToolMissingError",
    "json_safe",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = SKIP_REASONS


def json_safe(value):
    """Strict JSON the way this tool writes it."""
    return _json_safe(value, "null", False)


class ToolMissingError(RuntimeError):
    """scikit-fem, numpy or scipy is not installed."""


class CapStoppedError(RuntimeError):
    """A memory, CPU-time or wall-time cap stopped the solver: no verdict (INDETERMINATE)."""


class InputError(ValueError):
    """The check input, the criteria or a file they name is unusable."""
