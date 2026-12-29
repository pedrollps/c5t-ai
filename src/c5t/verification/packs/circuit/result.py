"""The result shape the circuit checks hand the judge, and the circuit pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = [
    "SKIP_REASONS",
    "CheckResult",
    "RunError",
    "Status",
    "ToolMissingError",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = SKIP_REASONS
    str_keys = True


class ToolMissingError(RuntimeError):
    """The program this check needs (ngspice, kicad-cli) is not on this machine."""


class RunError(RuntimeError):
    """The program crashed, timed out or wrote something unusable."""
