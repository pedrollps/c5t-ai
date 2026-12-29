"""Defines the result a check returns and the errors the pack raises."""

from __future__ import annotations

from c5t.core.check_result import CheckResult as _CheckResult
from c5t.core.check_result import Status

__all__ = [
    "SKIP_REASONS",
    "BadInputError",
    "BuildError",
    "CheckResult",
    "RenderError",
    "Status",
    "ToolMissingError",
]

SKIP_REASONS = ("tool_missing",)


class CheckResult(_CheckResult):
    """This tool's check result: the shared shape with its own SKIPPED reasons."""

    skip_reasons = None
    nonfinite = "keep"


class BadInputError(ValueError):
    """An input file, style, receipt or report spec is missing or malformed."""


class ToolMissingError(RuntimeError):
    """An outside program (pdflatex, tectonic, vale) is not on PATH."""


class RenderError(ValueError):
    """The report can't be rendered as written (for example a number with no receipt)."""


class BuildError(RuntimeError):
    """The TeX engine ran but did not produce a PDF."""
