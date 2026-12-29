"""The result shape the Lean checks hand the judge, and the Lean pack's errors."""

from __future__ import annotations

from c5t.core.check_result import SEVERITY, Status, worst
from c5t.core.check_result import CheckResult as _CheckResult

__all__ = [
    "SEVERITY",
    "SKIP_REASONS",
    "BadInputError",
    "CheckResult",
    "LeanTimeoutError",
    "LeanToolError",
    "Status",
    "ToolMissingError",
    "worst",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = SKIP_REASONS
    str_keys = True


class BadInputError(ValueError):
    """The check's input, the claim registry or a proof file is unusable."""


class ToolMissingError(RuntimeError):
    """Lean, lake or LeanInteract is not available."""


class LeanTimeoutError(RuntimeError):
    """Lean did not finish within the time limit."""


class LeanToolError(RuntimeError):
    """The Lean runner itself failed (not the proof): INDETERMINATE."""
