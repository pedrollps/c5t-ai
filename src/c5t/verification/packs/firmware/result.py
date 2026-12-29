"""The result shape the firmware checks hand the judge, and the firmware pack's errors."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = [
    "SKIP_REASONS",
    "BuildError",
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
    """A tool this check needs (a C compiler, Renode) is not available."""


class BuildError(RuntimeError):
    """The C sources under test did not compile."""


class RunError(RuntimeError):
    """The compiled harness crashed, timed out or printed something unusable."""
