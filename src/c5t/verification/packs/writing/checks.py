"""Lists the pack's checks by id and turns their errors into FAIL or SKIPPED results."""

from __future__ import annotations

from collections.abc import Callable

from c5t.verification.packs.writing import style_checks, writing_checks
from c5t.verification.packs.writing.inputs import CheckInput, result
from c5t.verification.packs.writing.result import (
    BadInputError,
    BuildError,
    CheckResult,
    RenderError,
    Status,
    ToolMissingError,
)

CHECKS: dict[str, Callable[[CheckInput], CheckResult]] = {
    "writing.numbers": writing_checks.numbers,
    "writing.markers": writing_checks.unfinished,
    "writing.equations": writing_checks.equation_lock,
    "writing.prose": writing_checks.prose,
    "style.contract": style_checks.contract,
    "style.content_invariant": style_checks.content_invariant,
    "style.reproducible": style_checks.reproducible,
    "style.parity": style_checks.style_parity,
}


def run_check(check_id: str, inp: CheckInput) -> CheckResult:
    """Run one check. Never raises for bad input or a missing tool: those are results."""
    evidence = {"check": check_id, "pack": "c5t-writing"}
    try:
        return CHECKS[check_id](inp)
    except ToolMissingError as exc:
        status = Status.SKIPPED if inp.optional else Status.FAIL
        return result(status, None, f"tool_missing: {exc}", evidence)
    except BadInputError as exc:
        return result(Status.FAIL, None, f"bad input: {exc}", evidence)
    except RenderError as exc:
        return result(Status.FAIL, None, f"render: {exc}", evidence)
    except BuildError as exc:
        return result(Status.FAIL, None, f"build: {exc}", evidence)
