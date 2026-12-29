"""Result shapes and errors shared by the checks."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = [
    "SKIP_REASONS",
    "CheckResult",
    "ModelRunError",
    "Status",
    "ToolMissingError",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = None
    nonfinite = "keep"


class ToolMissingError(RuntimeError):
    """pycma or SALib is not installed."""


class ModelRunError(RuntimeError):
    """The simulation ran but the output is not defined (for example no peak)."""
