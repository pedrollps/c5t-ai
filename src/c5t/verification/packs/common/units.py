"""The one Pint registry shared by every C5T pack.

Pint refuses to operate on quantities from two different registries, so each
pack creating its own ``UnitRegistry`` is a latent ``ValueError``. The registry
lives here, is exported as :data:`ureg`, and every consumer imports it instead
of constructing another one. The helpers only do contract-level work: parse a
unit, convert a value to SI, and compare two quantities with a dimensional
tolerance. Domain rules (which unit is right for a signal, an actuator, a
paper equation) stay in phys, paper and control.
"""

from __future__ import annotations

import math

import pint

__all__ = [
    "Q_",
    "UnitError",
    "close_quantities",
    "parse_unit",
    "same_dimension",
    "to_si",
    "ureg",
]

#: The single registry for the whole ecosystem.
ureg = pint.UnitRegistry()
pint.set_application_registry(ureg)
Q_ = ureg.Quantity


class UnitError(ValueError):
    """A unit string is empty, malformed or not a multiplicative unit."""


def parse_unit(text: object) -> pint.Unit:
    """Parse ``text`` with the shared registry; raise :class:`UnitError`."""
    if not isinstance(text, str) or not text.strip():
        raise UnitError("unit must be a non-empty str")
    try:
        parsed = ureg.Unit(text)
    except (pint.errors.PintError, ValueError, TypeError, ZeroDivisionError) as exc:
        raise UnitError(f"unit {text!r} is not a unit Pint can parse: {exc}") from exc
    return parsed


def _delta_to_si(value: object, unit: object) -> float:
    """Convert a difference in ``unit`` to SI (``1 degC`` is ``1 K``, not ``274.15 K``)."""
    parsed = parse_unit(unit)
    if not ureg.Quantity(1.0, parsed)._is_multiplicative:
        parsed = parse_unit(f"delta_{unit}")
    try:
        return float(ureg.Quantity(float(value), parsed).to_base_units().magnitude)
    except (pint.errors.PintError, ValueError, TypeError, ZeroDivisionError) as exc:
        raise UnitError(f"cannot convert delta {value!r} {unit!r} to SI: {exc}") from exc


def to_si(value: object, unit: object) -> float:
    """Convert ``value`` in ``unit`` to the registry's base unit."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise UnitError("value must be a finite number")
    parsed = parse_unit(unit)
    try:
        converted = ureg.Quantity(float(value), parsed).to_base_units()
    except (pint.errors.PintError, ValueError, TypeError, ZeroDivisionError) as exc:
        raise UnitError(f"cannot convert {value!r} {unit!r} to SI: {exc}") from exc
    return float(converted.magnitude)


def same_dimension(left: object, right: object) -> bool:
    """Whether two unit strings have the same dimensionality."""
    return parse_unit(left).dimensionality == parse_unit(right).dimensionality


def _validate_tolerances(rtol, atol):
    if (
        isinstance(rtol, bool)
        or isinstance(atol, bool)
        or not isinstance(rtol, (int, float))
        or not isinstance(atol, (int, float))
        or not math.isfinite(rtol)
        or not math.isfinite(atol)
        or rtol < 0
        or atol < 0
    ):
        raise UnitError("rtol and atol must be finite numbers >= 0")


def close_quantities(
    left: object,
    left_unit: object,
    right: object,
    right_unit: object,
    *,
    rtol: object,
    atol: object,
    atol_unit: object | None = None,
) -> bool:
    """Dimensional comparison with ``abs(a - b) <= atol + rtol * abs(b)``.

    ``atol_unit`` is the unit of a *difference*; it defaults to ``right_unit``.
    Offset units are converted as deltas (``1 degC`` -> ``1 K``), never as an
    absolute temperature (which would turn ``1 degC`` into ``274.15 K``).
    """
    _validate_tolerances(rtol, atol)
    if rtol == 0 and atol == 0:
        raise UnitError("rtol and atol must not both be zero")
    if not same_dimension(left_unit, right_unit):
        raise UnitError("quantities have different dimensions")
    a = to_si(left, left_unit)
    b = to_si(right, right_unit)
    tolerance = _delta_to_si(atol, right_unit if atol_unit is None else atol_unit)
    return abs(a - b) <= tolerance + rtol * abs(b)
