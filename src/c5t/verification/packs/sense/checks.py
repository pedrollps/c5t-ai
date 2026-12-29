"""The three sense checks: units agree, nothing is created, nothing passes a physical limit.

Each PASS names its rule as the locked reference (the rule itself is the reference, written
here and in the README), so an extrapolated claim that rests on them is checked against a
fixed rule, not a model's word.

- ``sense.units``: every term of a sum or an equation has the same dimension (and, when the
  input says so, the dimension expected for the result).
- ``sense.balance``: what goes in equals what comes out plus what is stored, within the given
  relative tolerance, all in one dimension (energy, power or mass). More out than in fails as
  "creates" what can't be created.
- ``sense.limits``: the value stays inside its physical limits: built-in ones for efficiency,
  probability, absolute temperature, mass and speed (below light speed), or bounds the input
  gives with units.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from c5t.verification.packs.sense.quantities import dims, quantity, registry
from c5t.verification.packs.sense.result import CheckResult, InputError, Status

Check = Callable[[dict[str, Any], Path], CheckResult]
BUILT_IN = {
    "efficiency": (0.0, 1.0, "dimensionless"),
    "probability": (0.0, 1.0, "dimensionless"),
    "absolute_temperature": (0.0, None, "kelvin"),
    "mass": (0.0, None, "kilogram"),
    "speed": (0.0, 299_792_458.0, "meter / second"),
}


def _result(
    status: Status, value: float | None, unit: str, reason: str, evidence: dict
) -> CheckResult:
    return CheckResult(value=value, unit=unit, status=status, evidence=evidence, reason=reason)


def units(data: dict[str, Any], _base: Path) -> CheckResult:
    terms = data.get("terms")
    if not isinstance(terms, list) or len(terms) < 2:
        raise InputError("terms: a list of at least two quantities")
    qs = [quantity(t, f"terms[{i}]") for i, t in enumerate(terms)]
    found = sorted({dims(q) for q in qs})
    evidence = {
        "dimensions": [dims(q) for q in qs],
        "reference": {"kind": "rule", "rule": "every term of a sum has one dimension"},
    }
    if "expect" in data:
        want = dims(registry().Quantity(1.0, str(data["expect"])))
        evidence["expected"] = want
        found = sorted(set(found) | {want})
    if len(found) == 1:
        return _result(Status.PASS, None, "", f"all terms are {found[0]}", evidence)
    return _result(Status.FAIL, None, "", f"dimensions differ: {', '.join(found)}", evidence)


def _sum(rows: Any, name: str, unit: Any) -> float:
    if not isinstance(rows, list):
        raise InputError(f"{name}: a list of quantities")
    total = 0.0
    for i, row in enumerate(rows):
        q = quantity(row, f"{name}[{i}]")
        if dims(q) != str(unit.dimensionality):
            raise InputError(f"{name}[{i}] is {dims(q)}, not {unit.dimensionality}")
        total += q.to(unit).magnitude
    return total


def balance(data: dict[str, Any], _base: Path) -> CheckResult:
    first = quantity((data.get("inflow") or [None])[0], "inflow[0]")
    unit = registry().Quantity(1.0, first.units)
    tol = float(data.get("tolerance", 0.01))
    flows = {k: _sum(data.get(k, []), k, unit) for k in ("inflow", "outflow", "stored")}
    gap = flows["inflow"] - flows["outflow"] - flows["stored"]
    share = abs(gap) / max(abs(flows["inflow"]), 1e-300)
    evidence = {
        "totals": flows,
        "unit": str(first.units),
        "tolerance": tol,
        "reference": {"kind": "rule", "rule": "in = out + stored (conservation)"},
    }
    if share <= tol:
        return _result(Status.PASS, gap, str(first.units), f"balances within {tol:.1%}", evidence)
    what = "creates" if gap < 0 else "loses"
    return _result(
        Status.FAIL,
        gap,
        str(first.units),
        f"{what} {abs(gap):.4g} {first.units} ({share:.1%} of the inflow)",
        evidence,
    )


def _bounds(data: dict[str, Any]) -> tuple[float | None, float | None, Any, str]:
    name = data.get("quantity")
    if name in BUILT_IN:
        low, high, unit = BUILT_IN[name]
        return low, high, registry().Quantity(1.0, unit).units, f"built-in limits for {name}"
    if "min" not in data and "max" not in data:
        raise InputError(f"quantity must be one of {sorted(BUILT_IN)}, or give min and/or max")
    low = quantity(data["min"], "min") if "min" in data else None
    high = quantity(data["max"], "max") if "max" in data else None
    unit = (low if low is not None else high).units
    to = lambda q: None if q is None else q.to(unit).magnitude  # noqa: E731
    return to(low), to(high), unit, "bounds given with the input"


def limits(data: dict[str, Any], _base: Path) -> CheckResult:
    low, high, unit, rule = _bounds(data)
    q = quantity(data, "value")
    if dims(q) != str(unit.dimensionality):
        raise InputError(f"value is {dims(q)}, the limits are {unit.dimensionality}")
    value = q.to(unit).magnitude
    evidence = {
        "low": low,
        "high": high,
        "unit": str(unit),
        "reference": {"kind": "rule", "rule": rule},
    }
    inside = (low is None or value >= low) and (high is None or value <= high)
    if inside:
        return _result(Status.PASS, value, str(unit), f"inside its limits ({rule})", evidence)
    return _result(
        Status.FAIL, value, str(unit), f"{value:.4g} {unit} is outside [{low}, {high}]", evidence
    )


def guarded(check: Check) -> Check:
    """Bad input is FAIL with the reason; a missing Pint is SKIPPED (optional) or FAIL."""

    def run(data: dict[str, Any], base: Path) -> CheckResult:
        try:
            return check(data, base)
        except ImportError:
            status = Status.SKIPPED if data.get("optional") is True else Status.FAIL
            return _result(status, None, "", "tool_missing: pint", {})
        except InputError as exc:
            return _result(Status.FAIL, None, "", f"bad input: {exc}", {})

    return run


CHECKS: dict[str, Check] = {
    "sense.units": guarded(units),
    "sense.balance": guarded(balance),
    "sense.limits": guarded(limits),
}
