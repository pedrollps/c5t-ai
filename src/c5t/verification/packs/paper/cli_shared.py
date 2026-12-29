"""Define paper command exit codes and validation helpers."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from . import verify

EXIT_ERROR = 2

#: Exit code for a successful command.
EXIT_OK = 0

#: Exit code for a verification that ran and concluded "no".
EXIT_FAIL = 1

#: Exit code for a verification that could not reach a verdict (git failure, no
#: protected base, an unreadable base copy). Distinct from FAIL and from PASS.
EXIT_INDETERMINATE = 3

#: How many hex characters of the canonical sha256 the approver must type.
CONFIRM_HEX_CHARS = 8

#: Set by agent harnesses; ``approve`` refuses while any is set (same list as core merge).
AGENT_ENV_MARKERS = (
    "C5T_AGENT",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_SANDBOX",
    "CURSOR_AGENT",
    "OPENCODE",
)

#: Optional ``[[symbol]]`` keys that make a row exportable as an EquationSpec.
_SPEC_KEYS = ("ident", "domain", "assumptions")

#: Names phys's restricted parser (or SymPy's namespace) already means something
#: by; an exported ident equal to one would change what ``expr`` parses to.
RESERVED_IDENTS = frozenset(
    {"E", "I", "S", "N", "O", "Q", "pi", "sin", "cos", "tan", "exp", "log", "sqrt", "Abs"}
)


def _fail(message: str) -> int:
    """Report one failure on stderr and return the error exit code."""
    print(f"c5t-paper: {message}", file=sys.stderr)
    return EXIT_ERROR


def _exit_for(verdicts: Sequence[verify.Verdict]) -> int:
    """FAIL beats INDETERMINATE beats PASS: a definite "no" is the stronger report."""
    statuses = {verdict.status for verdict in verdicts}
    if verify.FAIL in statuses:
        return EXIT_FAIL
    if verify.INDETERMINATE in statuses or not verdicts:
        return EXIT_INDETERMINATE
    return EXIT_OK


def _is_tty(stream: object) -> bool:
    """True only for a stream that says it is a terminal; anything odd is not."""
    try:
        return bool(stream.isatty())  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return False
