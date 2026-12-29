"""Numeric conservation: energy and power balances.

Two narrow questions:

* :func:`check_energy_balance` — does ``initial + energy_in - energy_out``
  equal ``final``?
* :func:`check_power_balance` — does ``power_in - power_out`` equal
  ``d_energy_dt``?

All inputs are assumed to be **in the same unit already**. This module never
converts units and never calls Pint; whether the units agree is the job of
``units.dimensions``. The numbers are taken exactly as given, whatever they are
called by the caller.

A balance holds when ``abs(residual) <= atol + rtol * scale``, where ``scale`` is
the sum of the absolute values of every input of that check (the natural scale
of floating-point cancellation, with no unit-dependent floor). Tolerances are
required from the caller (Base B), never hidden defaults. Conservation is
necessary but not sufficient for physical validity: a balanced ledger can still
describe an impossible system.

Invalid arguments (``bool``, non-numbers, NaN, infinities, negative or
non-finite tolerances, or a residual/tolerance that overflows) become
``INDETERMINATE`` with a stable reason and JSON-safe evidence; they never raise.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from c5t.verification.packs.common import OracleResult, Status

__all__ = ["CHECK_ID", "POWER_CHECK_ID", "check_energy_balance", "check_power_balance"]

#: Dotted id the energy balance reports under.
CHECK_ID = "energy.balance"

#: Dotted id the power balance reports under.
POWER_CHECK_ID = "energy.power_balance"


def _safe_repr(value: object) -> str:
    """Render any input as a str; a broken ``__repr__`` must not escape."""
    try:
        return repr(value)
    except Exception:
        return f"<unrepresentable {type(value).__name__}>"


def _as_finite(value: object) -> tuple[float | None, str | None]:
    """Return ``(float, None)`` for a finite int/float, else ``(None, error)``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "not a number"
    try:
        number = float(value)
    except OverflowError:  # an int too large for a float
        return None, "not finite"
    if not math.isfinite(number):
        return None, "not finite"
    return number, None


def _balance_values(inputs, rtol, atol):
    numbers: dict[str, float] = {}
    errors: list[dict[str, object]] = []
    for name, raw in (*inputs.items(), ("rtol", rtol), ("atol", atol)):
        number, error = _as_finite(raw)
        if number is not None and name in ("rtol", "atol") and number < 0:
            error = "negative tolerance"
        if number is not None and error is None:
            numbers[name] = number
        else:
            errors.append(
                {
                    "field": name,
                    "input_type": type(raw).__name__,
                    "input_repr": _safe_repr(raw),
                    "error": error,
                }
            )
    return numbers, errors


def _balance_verdict(residual, tolerance, evidence, label, check_id, rtol_f, atol_f, scale):
    # Finite inputs can still overflow (1e308 + 1e308); that is a gap, not a verdict.
    if not (math.isfinite(residual) and math.isfinite(tolerance)):
        bad = "residual" if not math.isfinite(residual) else "tolerance"
        return OracleResult(
            check=check_id,
            status=Status.INDETERMINATE,
            evidence=evidence,
            reason=f"{label} {bad} overflowed to a non-finite value",
        )

    evidence["residual"] = residual
    evidence["tolerance"] = tolerance
    passed = abs(residual) <= tolerance
    return OracleResult(
        check=check_id,
        status=Status.PASS if passed else Status.FAIL,
        value=residual,
        tolerance={"rtol": rtol_f, "atol": atol_f},
        evidence=evidence,
        reason=None
        if passed
        else (
            f"{label} violated: |residual| {abs(residual):.6g} exceeds tolerance "
            f"{tolerance:.6g} (scale {scale:.6g})"
        ),
    )


def _balance(
    check_id: str,
    label: str,
    inputs: dict[str, object],
    rtol: object,
    atol: object,
    residual_of: Callable[[dict[str, float]], float],
) -> OracleResult:
    """Validate, compute the residual, and judge it against the tolerance."""
    numbers, errors = _balance_values(inputs, rtol, atol)

    if errors:
        return OracleResult(
            check=check_id,
            status=Status.INDETERMINATE,
            evidence={"valid_inputs": numbers, "invalid": errors},
            reason=f"invalid argument(s): {', '.join(str(e['field']) for e in errors)}",
        )

    rtol_f, atol_f = numbers["rtol"], numbers["atol"]
    values = {name: numbers[name] for name in inputs}
    residual = residual_of(values)
    try:
        scale = math.fsum(abs(v) for v in values.values())
    except OverflowError:
        scale = math.inf
    if not math.isfinite(scale):
        return OracleResult(
            check=check_id,
            status=Status.INDETERMINATE,
            evidence={**values, "rtol": rtol_f, "atol": atol_f, "scale": "overflow"},
            reason=f"{label} scale overflowed to a non-finite value",
        )
    tolerance = atol_f + rtol_f * scale
    evidence: dict[str, object] = {**values, "rtol": rtol_f, "atol": atol_f, "scale": scale}

    return _balance_verdict(residual, tolerance, evidence, label, check_id, rtol_f, atol_f, scale)


def check_energy_balance(
    *,
    initial: float,
    energy_in: float,
    energy_out: float,
    final: float,
    rtol: float,
    atol: float,
) -> OracleResult:
    """Check ``initial + energy_in - energy_out == final`` within tolerance.

    Inputs must share one unit; nothing is converted. ``residual`` in evidence
    is ``initial + energy_in - energy_out - final``. Returns PASS, FAIL, or
    INDETERMINATE (invalid argument or overflow) under :data:`CHECK_ID`.
    """
    return _balance(
        CHECK_ID,
        "energy balance",
        {"initial": initial, "final": final, "energy_in": energy_in, "energy_out": energy_out},
        rtol,
        atol,
        lambda v: v["initial"] + v["energy_in"] - v["energy_out"] - v["final"],
    )


def check_power_balance(
    *,
    power_in: float,
    power_out: float,
    d_energy_dt: float,
    rtol: float,
    atol: float,
) -> OracleResult:
    """Check ``power_in - power_out == d_energy_dt`` within tolerance.

    Inputs must share one unit; nothing is converted. ``residual`` in evidence
    is ``power_in - power_out - d_energy_dt``. Returns PASS, FAIL, or
    INDETERMINATE (invalid argument or overflow) under :data:`POWER_CHECK_ID`.
    """
    return _balance(
        POWER_CHECK_ID,
        "power balance",
        {"power_in": power_in, "power_out": power_out, "d_energy_dt": d_energy_dt},
        rtol,
        atol,
        lambda v: v["power_in"] - v["power_out"] - v["d_energy_dt"],
    )
