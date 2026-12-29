"""Tier 1 checks for a derived result: exact number, labelled origin, two derivations, limits.

Every declaration that can change a verdict is a required keyword argument (Base B owns
it). Bad input is ``INDETERMINATE`` with JSON-safe evidence; nothing raises.

* :func:`check_arithmetic` — a reported number equals its expression, evaluated by SymPy on
  exact rationals (a decimal such as ``0.1`` is read as ``1/10``) with 30 digits.
* :func:`check_origin` — every number carries one of :data:`ORIGINS` and a reference. ``PASS``
  says the labels are there, never that a cited value is right.
* :func:`check_two_derivations` — at least two derivations by differently named methods all
  equal the result. The names are the caller's word: the check cannot prove independence.
* :func:`check_limits` — the expression tends to the expected form in each declared limit and
  its value at one point is within ``decades`` powers of ten of the expected magnitude.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import sympy

from c5t.verification.packs.common import OracleResult, Status

from .equations import _Indeterminate, _number, _parse, _schema, _text, _value
from .equations import check_equation_equivalent as _equivalent
from .exact import Pair, _run, _safe

__all__ = [
    "ARITHMETIC_CHECK_ID",
    "LIMITS_CHECK_ID",
    "ORIGINS",
    "ORIGIN_CHECK_ID",
    "TWO_DERIVATIONS_CHECK_ID",
    "check_arithmetic",
    "check_limits",
    "check_origin",
    "check_two_derivations",
]

ARITHMETIC_CHECK_ID = "exact.arithmetic"
ORIGIN_CHECK_ID = "provenance.origin"
TWO_DERIVATIONS_CHECK_ID = "equations.two_derivations"
LIMITS_CHECK_ID = "equations.limits"

#: Where a number may come from: the core's own words
#: (``c5t.verification.loop.decisions.CONFIDENCES``).
ORIGINS = frozenset({"COMPUTED", "CITED", "ESTIMATED"})

_INFINITY = {"oo": sympy.oo, "-oo": -sympy.oo}


def _result(check: str, failures: list[str], gaps: list[str], ev: dict[str, object]):
    """FAIL beats INDETERMINATE beats PASS."""
    status = Status.FAIL if failures else Status.INDETERMINATE if gaps else Status.PASS
    reason = "; ".join(failures or gaps) or None
    return OracleResult(check=check, status=status, evidence=ev, reason=reason)


def _rows(raw: object, field: str, keys: set[str], minimum: int = 1) -> list[dict[str, object]]:
    if not isinstance(raw, (list, tuple)) or len(raw) < minimum:
        raise _Indeterminate(f"{field} must be a list of at least {minimum}")
    if not all(isinstance(row, dict) and set(row) == keys for row in raw):
        raise _Indeterminate(f"each of {field} must have exactly the keys {sorted(keys)}")
    return list(raw)


def _rational(value: object, field: str) -> sympy.Rational:
    _number(value, field)
    return sympy.Rational(repr(value))  # the decimal as written, not its binary neighbour


def check_arithmetic(
    *, expression: str, values: Mapping[str, float], observed: float, rtol: float, atol: float
) -> OracleResult:
    """``observed`` against ``expression`` evaluated exactly at ``values``."""

    def compute() -> tuple[Pair, dict[str, object]]:
        if not isinstance(values, Mapping):
            raise _Indeterminate("values must be a dict")
        schema = {n: {"domain": [v, v], "assumptions": ["real"]} for n, v in values.items()}
        made = _schema(schema)[0] if schema else {}
        expr = _parse(expression, "expression", made)
        expr = expr.xreplace({f: sympy.Rational(str(f)) for f in expr.atoms(sympy.Float)})
        exact = expr.subs({made[n]: _rational(v, n) for n, v in values.items()})
        return (_value(exact, {}), _number(observed, "observed")), {"exact": _text(exact)[:500]}

    inputs = {"expression": expression, "values": values, "observed": observed}
    return _run(ARITHMETIC_CHECK_ID, "exact_arithmetic", inputs, rtol, atol, compute)


def _record_origin(row, seen, failures):
    name, origin, ref = row["name"], row["origin"], row["ref"]
    if not isinstance(name, str) or not name.strip() or name in seen:
        raise _Indeterminate("each number needs its own non-empty name")
    _number(row["value"], name)
    seen[name] = origin if isinstance(origin, str) else _safe(origin)
    if not isinstance(origin, str) or origin not in ORIGINS:
        failures.append(f"{name} has no valid origin label")
    elif not isinstance(ref, str) or not ref.strip():
        failures.append(f"{name} is {origin} but names no reference")


def check_origin(*, numbers: object) -> OracleResult:
    """``numbers``: ``[{"name", "value", "origin", "ref"}]``; a missing or unknown label FAILs."""
    evidence: dict[str, object] = {"allowed": sorted(ORIGINS)}
    try:
        rows = _rows(numbers, "numbers", {"name", "value", "origin", "ref"})
        seen: dict[str, object] = {}
        failures: list[str] = []
        for row in rows:
            _record_origin(row, seen, failures)
    except _Indeterminate as exc:
        return _result(ORIGIN_CHECK_ID, [], [f"invalid argument: {exc}"], evidence)
    return _result(ORIGIN_CHECK_ID, failures, [], evidence | {"origins": seen})


def _judge(label: str, got: OracleResult, failures: list[str], gaps: list[str]) -> None:
    if got.status is Status.FAIL:
        failures.append(f"{label}: {got.reason}")
    elif got.status is not Status.PASS:
        gaps.append(f"{label}: {got.reason}")


def check_two_derivations(
    *,
    result: str,
    derivations: object,
    symbols: dict[str, dict[str, object]],
    rtol: float,
    atol: float,
    seed: int,
    n_points: int,
    allow_numeric: bool,
) -> OracleResult:
    """``derivations``: ``[{"method", "expression"}]``, each compared with ``result``."""
    evidence: dict[str, object] = {"result": str(result)[:200]}
    failures: list[str] = []
    gaps: list[str] = []
    try:
        rows = _rows(derivations, "derivations", {"method", "expression"}, minimum=2)
        methods = [row["method"] for row in rows]
        if not all(isinstance(m, str) and m.strip() for m in methods):
            raise _Indeterminate("each derivation needs a non-empty method")
        if len({str(m).strip().lower() for m in methods}) < len(methods):
            raise _Indeterminate("two derivations name the same method")
    except _Indeterminate as exc:
        return _result(TWO_DERIVATIONS_CHECK_ID, [], [f"invalid argument: {exc}"], evidence)
    options = dict(rtol=rtol, atol=atol, seed=seed, n_points=n_points, allow_numeric=allow_numeric)
    compared: dict[str, object] = {}
    for row in rows:
        got = _equivalent(actual=row["expression"], expected=result, symbols=symbols, **options)  # type: ignore[arg-type]
        compared[str(row["method"])] = {
            "expression": str(row["expression"])[:200],
            "status": got.status.value,
            "how": got.evidence["method"],
        }
        _judge(str(row["method"]), got, failures, gaps)
    return _result(TWO_DERIVATIONS_CHECK_ID, failures, gaps, evidence | {"derivations": compared})


def _limit(expr: sympy.Expr, symbol: sympy.Symbol, to: object, domain: list[float]) -> sympy.Expr:
    """Limit from inside the declared domain; both sides when the point is interior."""
    if isinstance(to, str) and to in _INFINITY:
        point, side = _INFINITY[to], "+"
    else:
        point = _rational(to, "limits.to")
        side = "+" if domain[0] >= point else "-" if domain[1] <= point else "+-"
    try:
        found = sympy.limit(expr, symbol, point, side)
    except (NotImplementedError, ValueError, TypeError) as exc:
        raise _Indeterminate(f"SymPy found no limit: {type(exc).__name__}") from None
    if found.has(sympy.Limit, sympy.nan, sympy.AccumBounds):
        raise _Indeterminate("SymPy found no limit")
    return found


def _judge_limits(limits, made, clean, expr, symbols, options, found, failures, gaps):
    for row in _rows(limits, "limits", {"symbol", "to", "expected"}):
        name, to, expected = row["symbol"], row["to"], row["expected"]
        if not isinstance(name, str) or name not in made:
            raise _Indeterminate(f"limits.symbol {_safe(name)!r} is not declared")
        value = _limit(expr, made[name], to, clean[name]["domain"])  # type: ignore[arg-type]
        found.append({"symbol": name, "to": str(to)[:50], "limit": _text(value)})
        label = f"limit {name} -> {to}"
        infinite = value.has(sympy.oo, -sympy.oo, sympy.zoo)
        if infinite or expected in _INFINITY:
            shown = f"{label} is {_text(value)}, expected {expected}"
            if infinite and not value.is_infinite and expected in _INFINITY:
                gaps.append(shown)  # oo*sign(...): SymPy could not settle the sign
            elif _text(value) != expected:
                failures.append(shown)
            continue
        got = _equivalent(actual=_text(value), expected=expected, symbols=symbols, **options)  # type: ignore[arg-type]
        _judge(label, got, failures, gaps)


def _judge_magnitude(magnitude, made, expr, evidence, failures):
    keys = {"at", "expected", "decades"}
    if not isinstance(magnitude, dict) or set(magnitude) != keys:
        raise _Indeterminate(f"magnitude must have exactly the keys {sorted(keys)}")
    at, expected = magnitude["at"], _number(magnitude["expected"], "magnitude.expected")
    decades = _number(magnitude["decades"], "magnitude.decades", minimum=0.0)
    if not isinstance(at, dict) or set(at) != set(made):
        raise _Indeterminate("magnitude.at must give a number for every symbol")
    value = _value(expr, {made[n]: _rational(v, n) for n, v in at.items()})
    if expected == 0:
        raise _Indeterminate("magnitude.expected must not be 0")
    off = math.log10(abs(value / expected)) if value else -math.inf
    evidence["magnitude"] = {"value": value, "expected": expected, "decades": decades}
    if value * expected <= 0 or abs(off) > decades:
        failures.append(
            f"order of magnitude: {value:.3g} is not within {decades:g} decade(s) of {expected:.3g}"
        )


def check_limits(
    *,
    expression: str,
    symbols: dict[str, dict[str, object]],
    limits: object,
    magnitude: object,
    rtol: float,
    atol: float,
    seed: int,
    n_points: int,
    allow_numeric: bool,
) -> OracleResult:
    """``limits``: ``[{"symbol", "to", "expected"}]`` with ``to`` a number, ``"oo"`` or ``"-oo"``.

    ``magnitude``: ``{"at": {symbol: number}, "expected": number, "decades": number}``.
    """
    evidence: dict[str, object] = {"expression": str(expression)[:200]}
    failures: list[str] = []
    gaps: list[str] = []
    options = dict(rtol=rtol, atol=atol, seed=seed, n_points=n_points, allow_numeric=allow_numeric)
    try:
        made, clean = _schema(symbols)
        expr = _parse(expression, "expression", made)
        found: list[dict[str, object]] = []
        evidence["limits"] = found
        _judge_limits(limits, made, clean, expr, symbols, options, found, failures, gaps)

        _judge_magnitude(magnitude, made, expr, evidence, failures)
    except _Indeterminate as exc:
        gaps.append(f"invalid argument: {exc}")
    return _result(LIMITS_CHECK_ID, failures, gaps, evidence)
