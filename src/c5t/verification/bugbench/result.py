"""The result shape the bug bench hands the judge (four statuses, reason required), and errors."""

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

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = SKIP_REASONS


def json_safe(value):
    """Strict JSON the way this tool writes it."""
    return _json_safe(value, "null", False)


class ToolMissingError(RuntimeError):
    """git or pytest is not installed."""


class InputError(ValueError):
    """The bug id, the diff or the criteria are unusable."""
