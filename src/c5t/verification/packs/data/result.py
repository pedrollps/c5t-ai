"""The result shape the data checks hand the judge, and the data pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status
from c5t.core.check_result import json_safe as _json_safe

__all__ = [
    "SKIP_REASONS",
    "CheckResult",
    "InputError",
    "Status",
    "ToolMissingError",
    "json_safe",
]

SKIP_REASONS = ("tool_missing", "license_missing")


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = SKIP_REASONS
    nonfinite = "text"


def json_safe(value):
    """Strict JSON the way this tool writes it."""
    return _json_safe(value, "text", False)


class ToolMissingError(RuntimeError):
    """A library this check needs (cantools, python-can, canopen) is not installed."""


class InputError(ValueError):
    """The check input or a file it points at is unusable."""
