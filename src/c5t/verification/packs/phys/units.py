"""Dimensional consistency, judged by Pint.

The question this check answers is narrow on purpose: *do these two unit
expressions describe the same physical dimension?* Not the same scale, not the
same unit — the same dimension. ``mm`` and ``m`` are both ``[length]`` and
therefore agree; ``N`` and ``J`` do not.

Everything Pint cannot make sense of is reported as ``INDETERMINATE`` with a
reason and evidence. A malformed expression is a gap in what we know, not a
failed physical claim, and it must never turn into an exception escaping the
check: callers batch these checks and reason over the results afterwards.

"Everything Pint cannot make sense of" includes expressions Pint *evaluates*
(``"m / 0"`` raises ``ZeroDivisionError``, not a ``PintError``) and inputs that
are not strings at all. Non-string inputs are rendered with :func:`_safe_repr`
before they reach evidence, so a ``float("nan")`` or a ``Path`` cannot poison
the result: the check still returns ``INDETERMINATE`` and ``to_json()`` works.
"""

from __future__ import annotations

import tokenize

import pint

from c5t.verification.packs.common import OracleResult, Status
from c5t.verification.packs.common.units import ureg

__all__ = ["CHECK_ID", "check_dimensions"]

#: Dotted id this check reports under.
CHECK_ID = "units.dimensions"

#: One registry for the module: building a registry is the expensive part of
#: Pint, and the default definitions are the only ones v0.1 needs.
_REGISTRY = ureg

#: Exponent rendering: dimensionality exponents are almost always small ints.
_EPSILON = 1e-12


def _format_exponent(exponent: float) -> str:
    """Render an exponent without a trailing ``.0`` when it is integral."""
    if abs(exponent - round(exponent)) < _EPSILON:
        return str(round(exponent))
    return f"{exponent:g}"


def _canonical_dimensionality(dimensionality: pint.util.UnitsContainer) -> str:
    """Render a Pint dimensionality as a stable, sorted string.

    Pint's own ``str()`` preserves insertion order, which varies with how the
    expression was written. Evidence is compared across runs and stored in
    reports, so the rendering here is canonical instead: keys sorted, positive
    exponents multiplied, negative exponents divided, dimensionless spelled out.
    """
    if not dimensionality:
        return "dimensionless"

    numerator: list[str] = []
    denominator: list[str] = []
    for name in sorted(dimensionality):
        exponent = dimensionality[name]
        magnitude = abs(exponent)
        token = (
            name if abs(magnitude - 1) < _EPSILON else f"{name} ** {_format_exponent(magnitude)}"
        )
        (numerator if exponent > 0 else denominator).append(token)

    def join(parts: list[str]) -> str:
        return " * ".join(parts) if parts else "1"

    if denominator:
        return f"{join(numerator)} / {join(denominator)}"
    return join(numerator)


def _safe_repr(text: object) -> str:
    """Render any input as a JSON-safe string for evidence.

    ``repr`` of a hostile object may itself raise, so the fallback is a type
    name. The result is always a ``str``: raw non-string input must never reach
    ``evidence``, or the ``OracleResult`` would refuse to build.
    """
    try:
        return repr(text)
    except Exception:  # a broken __repr__ must not escape the check
        return f"<unrepresentable {type(text).__name__}>"


def _parse(text: object, field: str) -> tuple[pint.Unit | None, dict[str, object] | None]:
    """Parse one unit expression.

    Returns ``(unit, None)`` on success and ``(None, error_evidence)`` on
    failure. Never raises: the caller decides what a bad expression means.
    """
    if not isinstance(text, str):
        return None, {
            "field": field,
            "input_type": type(text).__name__,
            "input_repr": _safe_repr(text),
            "error": "not a string",
            "message": f"{field} must be a unit string, got {type(text).__name__}",
        }
    if not text.strip():
        return None, {
            "field": field,
            "input": text,
            "error": "empty expression",
            "message": f"{field} is empty; there is no unit to compare",
        }

    try:
        # Pint evaluates the expression, so "m / 0" raises ZeroDivisionError,
        # which is neither a PintError nor a ValueError. Catch it explicitly:
        # a hostile expression is an indeterminate parse, not a crash.
        return _REGISTRY.Unit(text), None
    except (
        pint.errors.PintError,
        tokenize.TokenError,
        ValueError,
        ZeroDivisionError,
    ) as exc:
        return None, {
            "field": field,
            "input": text,
            "error": type(exc).__name__,
            "message": str(exc).strip().splitlines()[0] if str(exc).strip() else repr(exc),
        }


def _dimension_verdict(actual_unit, expected_unit, evidence, actual, expected):
    actual_dim = _REGISTRY.get_dimensionality(actual_unit)
    expected_dim = _REGISTRY.get_dimensionality(expected_unit)
    actual_dim_text = _canonical_dimensionality(actual_dim)
    expected_dim_text = _canonical_dimensionality(expected_dim)

    evidence["actual_dimensionality"] = actual_dim_text
    evidence["expected_dimensionality"] = expected_dim_text

    if actual_dim == expected_dim:
        return OracleResult(check=CHECK_ID, status=Status.PASS, evidence=evidence)

    return OracleResult(
        check=CHECK_ID,
        status=Status.FAIL,
        evidence=evidence,
        reason=(
            f"dimension mismatch: {actual!r} is {actual_dim_text}, "
            f"but {expected!r} is {expected_dim_text}"
        ),
    )


def check_dimensions(actual: str, expected: str) -> OracleResult:
    """Compare the dimensionality of two unit expressions.

    Args:
        actual: The unit expression found in the artifact, e.g. ``"N"``.
        expected: The unit expression the specification requires, e.g.
            ``"kg*m/s**2"``.

    Returns:
        An :class:`~c5t.verification.packs.common.OracleResult` under :data:`CHECK_ID`:

        * ``PASS`` when both expressions share a dimension (scale ignored);
        * ``FAIL`` when they parse but disagree dimensionally;
        * ``INDETERMINATE`` when either expression cannot be parsed, with the
          offending input and the parser's complaint in ``evidence``.
    """
    # Only strings may travel raw in evidence: a float("nan") or a Path would
    # make the OracleResult refuse to build (it validates JSON-safety), turning
    # a bad input into an exception. Non-strings keep their exact rendering plus
    # their type, which is what a reviewer needs anyway.
    evidence: dict[str, object] = {
        "actual": actual if isinstance(actual, str) else _safe_repr(actual),
        "expected": expected if isinstance(expected, str) else _safe_repr(expected),
    }

    actual_unit, actual_error = _parse(actual, "actual")
    expected_unit, expected_error = _parse(expected, "expected")

    if actual_error is not None or expected_error is not None:
        parse_errors = [err for err in (actual_error, expected_error) if err is not None]
        evidence["parse_errors"] = parse_errors
        bad = ", ".join(str(err["field"]) for err in parse_errors)
        return OracleResult(
            check=CHECK_ID,
            status=Status.INDETERMINATE,
            evidence=evidence,
            reason=f"could not parse unit expression for {bad}",
        )

    return _dimension_verdict(actual_unit, expected_unit, evidence, actual, expected)
