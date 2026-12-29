"""One generic guard between a check that can fail and a verdict that is safe.

Every pack writes checks: small functions that answer one question and return
one :class:`~c5t.verification.packs.common.contract.OracleResult`. Each of them can go wrong in
ways nobody enumerated — a division by zero, a unit library raising its own
exception type, a file that vanished between ``stat`` and ``open``. Hardening
them one at a time means the next check someone writes is unprotected again.

:func:`run_check` inverts that: the caller states the check id it is running,
the runner calls the function and *any* ordinary exception becomes an
``INDETERMINATE`` verdict with the error's type and message in ``evidence``.
A check that cannot run is not a pass and not a fail — it is a fact about the
run, and the contract already has a status for that.

Deliberately not caught: :class:`BaseException` subclasses that are not
:class:`Exception` (``KeyboardInterrupt``, ``SystemExit``, ``GeneratorExit``).
Those are the operator stopping the program, not the check failing, and a
runner that swallows them makes Ctrl-C and ``sys.exit`` stop working.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from .contract import OracleResult, Status

__all__ = ["run_check"]

#: What a check is allowed to be: any callable that returns a result.
_Result = TypeVar("_Result")


def run_check(
    check_id: str,
    fn: Callable[..., OracleResult],
    *args: object,
    **kwargs: object,
) -> OracleResult:
    """Call ``fn(*args, **kwargs)`` and never let an exception escape.

    Args:
        check_id: Dotted id of the check being run, e.g. ``"units.dimensions"``.
            Names the verdict when ``fn`` raises; used verbatim in ``evidence``
            and in the ``reason`` so a failed run is traceable to its check.
        fn: The check itself. Must return an :class:`OracleResult`.
        *args: Positional arguments passed through to ``fn``.
        **kwargs: Keyword arguments passed through to ``fn``.

    Returns:
        The :class:`OracleResult` ``fn`` returned, unchanged, when it succeeds.
        Otherwise an ``INDETERMINATE`` result whose ``evidence`` carries
        ``{"error": <exception class name>, "message": <str(exc)>}`` and whose
        ``reason`` names the check and the error.

    Raises:
        ValueError: ``check_id`` is not a non-empty string, or ``fn`` is not
            callable. A misconfigured runner is a programming error in the
            caller, not a fact about the subject, so it is not a verdict.
        BaseException: Whatever ``fn`` raised that is not an ``Exception``
            (``KeyboardInterrupt``, ``SystemExit``) is re-raised untouched.
    """
    if not isinstance(check_id, str) or not check_id.strip():
        raise ValueError("check_id must be a non-empty str")
    if not callable(fn):
        raise ValueError(f"fn must be callable, got {type(fn).__name__}")

    try:
        result = fn(*args, **kwargs)
    except Exception as exc:  # this is the whole point of the function
        return _indeterminate(check_id, exc)

    if not isinstance(result, OracleResult):
        # A check that returns the wrong type is a broken check, and saying so
        # in the same shape as a raised exception keeps one failure path.
        return _indeterminate(
            check_id,
            TypeError(f"check {check_id!r} returned {type(result).__name__}, not OracleResult"),
        )
    return result


def _indeterminate(check_id: str, exc: Exception) -> OracleResult:
    """Build the ``INDETERMINATE`` verdict for one failed check run."""
    error_type = type(exc).__name__
    message = str(exc)
    return OracleResult(
        check=check_id,
        status=Status.INDETERMINATE,
        evidence={"error": error_type, "message": message},
        reason=f"check {check_id!r} did not complete: {error_type}: {message}".rstrip(": "),
    )
