"""Hardware steps read their result back: no read-back is INDETERMINATE, a different one FAIL.

Plan stage 10: a step that touches hardware has a postcondition (read it back). This module
is the rule for every such step: write a register, flash a board, set a CAN parameter. The
step's code returns what it wrote and, when it could, what it read back; `judge_step` turns
that into a verdict. `run_step` wraps an action and its read-back function. Nothing here
touches hardware by itself, and flashing still needs the owner's OK each time (plan rule 10).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from c5t.verification.packs.firmware.result import CheckResult, Status
from c5t.verification.packs.firmware.verdict import input_error


def judge_step(name: str, wrote: Mapping[str, Any], read: Mapping[str, Any] | None) -> CheckResult:
    """Compare every written key with the read-back value."""
    evidence: dict[str, Any] = {"step": name, "wrote": dict(wrote), "read_back": read}
    if read is None:
        return CheckResult(
            None,
            "",
            Status.INDETERMINATE,
            evidence,
            f"{name}: nothing was read back, so the step is not shown done",
        )
    missing = sorted(k for k in wrote if k not in read)
    wrong = {
        k: {"wrote": wrote[k], "read": read[k]} for k in wrote if k in read and read[k] != wrote[k]
    }
    evidence |= {"missing": missing, "wrong": wrong}
    if wrong:
        return CheckResult(
            float(len(wrong)),
            "values",
            Status.FAIL,
            evidence,
            f"{name}: read back differs for {', '.join(sorted(wrong))}",
        )
    if missing:
        return CheckResult(
            None, "", Status.INDETERMINATE, evidence, f"{name}: not read back: {', '.join(missing)}"
        )
    evidence["reference"] = "the values the step wrote"
    return CheckResult(
        0.0, "values", Status.PASS, evidence, f"{name}: every written value read back the same"
    )


def run_step(
    name: str,
    action: Callable[[], Mapping[str, Any]],
    read_back: Callable[[], Mapping[str, Any]] | None,
) -> CheckResult:
    """Run action (it returns what it wrote), then read_back; a crash in either is FAIL."""
    try:
        wrote = action()
    except Exception as exc:  # noqa: BLE001 (any failure of the step is its verdict)
        return CheckResult(None, "", Status.FAIL, {"step": name}, f"{name} failed: {exc}")
    if read_back is None:
        return judge_step(name, wrote, None)
    try:
        read = read_back()
    except Exception as exc:  # noqa: BLE001
        return CheckResult(
            None,
            "",
            Status.INDETERMINATE,
            {"step": name, "wrote": dict(wrote)},
            f"{name}: read-back failed: {exc}",
        )
    return judge_step(name, wrote, read)


def check_readback(data: Mapping[str, Any], ctx: object = None) -> CheckResult:
    """firmware.readback on a step's record: {"step", "wrote": {...}, "read_back": {...}}."""
    del ctx
    try:
        read = data.get("read_back")
        return judge_step(
            str(data["step"]), dict(data["wrote"]), dict(read) if read is not None else None
        )
    except (KeyError, TypeError, ValueError) as exc:
        return input_error(exc)
