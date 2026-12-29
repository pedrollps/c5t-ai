"""Tier 2 checks: well-posedness, Lipschitz lower bound, bitwise reproducibility.

Every declaration that can change a verdict is a required keyword argument
(Base B owns it); nothing has a hidden default and no tolerance is added here.
Bad input (``bool``, NaN/Inf, wrong shape, undeclared names) is ``INDETERMINATE``
with a stable reason and JSON-safe evidence; nothing raises.

* :func:`check_well_posed` — inputs lie inside the declared domain and every
  declared condition is ``True``. Outside the domain or bad input is
  ``INDETERMINATE``; a declared condition that is ``False`` is ``FAIL``.
* :func:`check_lipschitz` — the largest sampled slope is a **lower bound** of the
  true constant. ``estimate > declared_bound`` is a proven ``FAIL``; otherwise
  ``PASS`` only says "no sampled violation" (evidence flags it as a lower bound).
* :func:`check_bitwise` — two runs must match bit-for-bit (IEEE-754 binary64
  patterns, so ``-0.0 != 0.0``) and the declared environment must be the one in
  force. A mismatch is never ``PASS``.
"""

from __future__ import annotations

import math
import os
import struct
from collections.abc import Mapping

from c5t.verification.packs.common import OracleResult, Status

from .energy import _as_finite, _safe_repr

__all__ = [
    "BITWISE_CHECK_ID",
    "LIPSCHITZ_CHECK_ID",
    "MAX_LIPSCHITZ_SAMPLES",
    "WELL_POSED_CHECK_ID",
    "check_bitwise",
    "check_lipschitz",
    "check_well_posed",
]

WELL_POSED_CHECK_ID = "numerics.well_posed"
LIPSCHITZ_CHECK_ID = "numerics.lipschitz"
BITWISE_CHECK_ID = "numerics.bitwise"

#: All pairs are compared (O(n^2)); more samples than this is refused, not truncated.
MAX_LIPSCHITZ_SAMPLES = 2000


def _indeterminate(check: str, reason: str, evidence: dict[str, object]) -> OracleResult:
    return OracleResult(check=check, status=Status.INDETERMINATE, evidence=evidence, reason=reason)


def _is_map(raw: object) -> bool:
    return isinstance(raw, Mapping) and all(isinstance(k, str) and k for k in raw)


def _check_mappings(inputs, domain, conditions, bad):
    if not _is_map(inputs) or not inputs:
        bad.append("inputs: expected a non-empty mapping with str keys")
    if not _is_map(domain) or not domain:
        bad.append("domain: expected a non-empty mapping with str keys")
    if not _is_map(conditions) or not conditions:
        bad.append("conditions: expected a non-empty mapping with str keys")
    elif not all(isinstance(v, bool) for v in conditions.values()):  # type: ignore[attr-defined]
        bad.append("conditions: every value must be a bool")


def _finite_interval(pair):
    lo = hi = None
    if isinstance(pair, (list, tuple)) and len(pair) == 2:
        lo, e1 = _as_finite(pair[0])
        hi, e2 = _as_finite(pair[1])
        if e1 or e2 or lo > hi:  # type: ignore[operator]
            lo = hi = None
    return lo, hi


def _read_domain(inputs, domain, bad, values, bounds):
    if not bad:
        for name in sorted(inputs):  # type: ignore[arg-type]
            number, err = _as_finite(inputs[name])  # type: ignore[index]
            pair = domain[name]  # type: ignore[index]
            lo, hi = _finite_interval(pair)
            if number is None:
                bad.append(f"inputs.{name}: {err}")
            if lo is None:
                bad.append(f"domain.{name}: expected finite (lo, hi) with lo <= hi")
            if number is not None and lo is not None:
                values[name], bounds[name] = number, [lo, hi]  # type: ignore[list-item]


def _domain_verdict(values, bounds, conditions):
    outside = [n for n, v in values.items() if not bounds[n][0] <= v <= bounds[n][1]]
    ev: dict[str, object] = {"inputs": values, "domain": bounds, "conditions": dict(conditions)}  # type: ignore[arg-type]
    if outside:
        ev["outside"] = outside
        return _indeterminate(
            WELL_POSED_CHECK_ID, "input outside the declared domain: " + ", ".join(outside), ev
        )
    violated = sorted(n for n, ok in conditions.items() if not ok)  # type: ignore[attr-defined]
    if violated:
        ev["violated"] = violated
        return OracleResult(
            check=WELL_POSED_CHECK_ID,
            status=Status.FAIL,
            evidence=ev,
            reason="declared condition(s) violated: " + ", ".join(violated),
        )
    return OracleResult(check=WELL_POSED_CHECK_ID, status=Status.PASS, evidence=ev)


def check_well_posed(*, inputs: object, domain: object, conditions: object) -> OracleResult:
    """Check ``inputs`` against ``domain`` ``{name: (lo, hi)}`` and ``conditions`` ``{name: bool}``.

    ``inputs`` and ``domain`` must name exactly the same variables; ``conditions``
    must be non-empty and every value a real ``bool`` (the caller evaluated them).
    """
    evidence: dict[str, object] = {
        "inputs": _safe_repr(inputs),
        "domain": _safe_repr(domain),
        "conditions": _safe_repr(conditions),
    }
    bad: list[str] = []
    values: dict[str, float] = {}
    bounds: dict[str, list[float]] = {}
    _check_mappings(inputs, domain, conditions, bad)
    if not bad and set(inputs) != set(domain):  # type: ignore[arg-type]
        bad.append("inputs and domain must name the same variables")
    _read_domain(inputs, domain, bad, values, bounds)
    if bad:
        return _indeterminate(
            WELL_POSED_CHECK_ID, "invalid argument(s): " + "; ".join(bad), evidence
        )

    return _domain_verdict(values, bounds, conditions)


def _floats(raw: object, label: str) -> tuple[list[float] | None, str | None]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        return None, f"{label}: not a sequence"
    out = []
    for i, item in enumerate(raw):
        number, err = _as_finite(item)
        if number is None:
            return None, f"{label}[{i}]: {err}"
        out.append(number)
    return out, None


def _sample_errors(ex, ey, eb, bound, x, y):
    bad = [m for m in (ex, ey, None if eb is None else f"declared_bound: {eb}") if m]
    if bound is not None and bound < 0:
        bad.append("declared_bound: negative")
    if x is not None and y is not None:
        if len(x) != len(y):
            bad.append("xs and ys differ in length")
        elif not 2 <= len(x) <= MAX_LIPSCHITZ_SAMPLES:
            bad.append(f"need 2..{MAX_LIPSCHITZ_SAMPLES} samples, got {len(x)}")
    return bad


def _pair_slopes(x, y, bound):
    best, pair = 0.0, None
    compared = 0
    from itertools import combinations

    for i, j in combinations(range(len(x)), 2):
        dx, dy = abs(x[j] - x[i]), abs(y[j] - y[i])
        if dx == 0:
            if dy != 0:
                ev = {"n": len(x), "declared_bound": bound, "pair": [i, j]}
                return OracleResult(
                    check=LIPSCHITZ_CHECK_ID,
                    status=Status.FAIL,
                    evidence=ev,
                    reason="same x with different y: not a function",
                )
            continue
        slope = dy / dx
        if not math.isfinite(slope):
            return _indeterminate(
                LIPSCHITZ_CHECK_ID, "slope overflowed", {"n": len(x), "pair": [i, j]}
            )
        compared += 1
        if slope > best:
            best, pair = slope, [i, j]
    return best, pair, compared


def _slope_verdict(x, compared, bound, best, pair):
    ev = {
        "n": len(x),
        "pairs_compared": compared,
        "declared_bound": bound,
        "estimate": best,
        "estimate_is_lower_bound": True,
        "argmax_pair": pair,
    }
    if compared == 0:
        return _indeterminate(LIPSCHITZ_CHECK_ID, "no pair with distinct x", ev)
    if best > bound:
        return OracleResult(
            check=LIPSCHITZ_CHECK_ID,
            status=Status.FAIL,
            value=best,
            evidence=ev,
            reason=f"sampled slope {best:.6g} exceeds declared bound {bound:.6g}",
        )
    return OracleResult(check=LIPSCHITZ_CHECK_ID, status=Status.PASS, value=best, evidence=ev)


def check_lipschitz(*, xs: object, ys: object, declared_bound: object) -> OracleResult:
    """Compare ``max |dy/dx|`` over all sample pairs with the declared bound ``L``.

    Strict comparison (``estimate <= L`` passes), no tolerance. Equal ``x`` with
    different ``y`` is not a function: ``FAIL``. ``value`` is the estimate.
    """
    evidence: dict[str, object] = {
        "xs": _safe_repr(xs)[:200],
        "ys": _safe_repr(ys)[:200],
        "declared_bound": _safe_repr(declared_bound),
    }
    x, ex = _floats(xs, "xs")
    y, ey = _floats(ys, "ys")
    bound, eb = _as_finite(declared_bound)
    bad = _sample_errors(ex, ey, eb, bound, x, y)
    if bad:
        return _indeterminate(
            LIPSCHITZ_CHECK_ID, "invalid argument(s): " + "; ".join(bad), evidence
        )
    if not (x is not None and y is not None and bound is not None):
        raise AssertionError("validated inputs missing or invalid")

    parsed = _pair_slopes(x, y, bound)
    if isinstance(parsed, OracleResult):
        return parsed
    best, pair, compared = parsed
    return _slope_verdict(x, compared, bound, best, pair)


def _bits(values: list[float]) -> list[str]:
    return [struct.pack(">d", v).hex() for v in values]


def _check_environment(environ, declared_environment, bad):
    env = os.environ if environ is None else environ
    if not _is_map(env):
        bad.append("environ: expected a mapping with str keys")
    if not _is_map(declared_environment) or not declared_environment:
        bad.append("declared_environment: expected a non-empty mapping with str keys")
    elif not all(isinstance(v, str) for v in declared_environment.values()):  # type: ignore[attr-defined]
        bad.append("declared_environment: values must be str")
    return env


def _compare_bits(a, b, ev):
    ba, bb = _bits(a), _bits(b)
    ev |= {"n_first": len(a), "n_second": len(b)}
    if len(a) != len(b):
        return OracleResult(
            check=BITWISE_CHECK_ID,
            status=Status.FAIL,
            evidence=ev,
            reason=f"length mismatch: {len(a)} vs {len(b)}",
        )
    diff = [i for i, (p, q) in enumerate(zip(ba, bb, strict=True)) if p != q]
    if diff:
        ev |= {"first_mismatch": diff[0], "bits": [ba[diff[0]], bb[diff[0]]]}
        return OracleResult(
            check=BITWISE_CHECK_ID,
            status=Status.FAIL,
            value=len(diff),
            evidence=ev,
            reason=f"{len(diff)} of {len(a)} samples differ bitwise",
        )
    return OracleResult(check=BITWISE_CHECK_ID, status=Status.PASS, value=0, evidence=ev)


def _bit_input_errors(ea, eb, a, b):
    bad = [m for m in (ea, eb) if m]
    if (a is not None and not a) or (b is not None and not b):
        bad.append("first and second must be non-empty")
    return bad


def _compare_in_environment(declared_environment, env, a, b):
    declared = dict(declared_environment)  # type: ignore[call-overload]
    actual = {k: env.get(k) for k in declared}  # type: ignore[attr-defined]
    ev: dict[str, object] = {"declared_environment": declared, "actual_environment": actual}
    wrong = sorted(k for k in declared if actual[k] != declared[k])
    if wrong:
        return _indeterminate(
            BITWISE_CHECK_ID, "environment differs from declared: " + ", ".join(wrong), ev
        )
    return _compare_bits(a, b, ev)


def check_bitwise(
    *, first: object, second: object, declared_environment: object, environ: object = None
) -> OracleResult:
    """Require ``first`` and ``second`` to be bit-identical under ``declared_environment``.

    ``declared_environment`` is a non-empty ``{name: value}`` of strings (ADR-0032:
    ``OPENBLAS_NUM_THREADS``, ``OMP_NUM_THREADS``, ``PYTHONHASHSEED``); each must be
    set to exactly that value in ``environ`` (``os.environ`` when ``None``),
    otherwise ``INDETERMINATE``. ``value`` is the number of differing samples.
    """
    evidence: dict[str, object] = {
        "first": _safe_repr(first)[:200],
        "second": _safe_repr(second)[:200],
        "declared_environment": _safe_repr(declared_environment),
    }
    a, ea = _floats(first, "first")
    b, eb = _floats(second, "second")
    bad = _bit_input_errors(ea, eb, a, b)
    env = _check_environment(environ, declared_environment, bad)
    if bad:
        return _indeterminate(BITWISE_CHECK_ID, "invalid argument(s): " + "; ".join(bad), evidence)
    if not (a is not None and b is not None):
        raise AssertionError("validated inputs missing or invalid")

    return _compare_in_environment(declared_environment, env, a, b)
