"""Exact analytical edge cases and a manufactured-solution (MMS) check.

Each check evaluates a closed-form answer and compares the caller's ``observed``
value with it: ``abs(observed - expected) <= atol + rtol * abs(expected)``.
``rtol`` and ``atol`` are required keyword arguments; there are no defaults.
Everything is deterministic, same-unit (no Pint), SymPy syntax only.

Invalid input (bool, non-number, NaN/Inf, negative or non-finite tolerance, wrong
domain, overflow) is ``INDETERMINATE`` with JSON-safe evidence; nothing raises.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import sympy

from c5t.verification.packs.common import OracleResult, Status

from .equations import _Indeterminate, _number, _parse, _text, _value

__all__ = [
    "HEAT_CHECK_ID",
    "MMS_CHECK_ID",
    "MSD_CHECK_ID",
    "RC_CHECK_ID",
    "check_heat_mode",
    "check_mms_heat_source",
    "check_msd_response",
    "check_rc_response",
]

MSD_CHECK_ID = "exact.msd"
RC_CHECK_ID = "exact.rc"
HEAT_CHECK_ID = "exact.heat_mode"
MMS_CHECK_ID = "exact.mms_heat_source"

#: |zeta - 1| below this is treated as critically damped (documented in evidence).
CRITICAL_BAND = 1e-9
MAX_MMS_POINTS = 1000

Pair = tuple[float | list[float], float | list[float]]


def _safe(value: object) -> object:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    try:
        return repr(value)[:200]
    except Exception:
        return f"<unrepresentable {type(value).__name__}>"


def _residual_verdict(
    evidence, extra, expected, actual, res_l, tol_l, rtol_f, atol_f, check_id, method
):
    evidence |= extra | {
        "expected": expected,
        "actual": actual,
        "residual": res_l if isinstance(expected, list) else res_l[0],
        "tolerance": {
            "rtol": rtol_f,
            "atol": atol_f,
            "bound": tol_l if isinstance(expected, list) else tol_l[0],
        },
    }
    worst = max(abs(r) for r in res_l)
    ok = all(abs(r) <= t for r, t in zip(res_l, tol_l, strict=True))
    return OracleResult(
        check=check_id,
        status=Status.PASS if ok else Status.FAIL,
        value=worst,
        tolerance={"rtol": rtol_f, "atol": atol_f},
        evidence=evidence,
        reason=None if ok else f"|residual| {worst:.6g} exceeds tolerance for {method}",
    )


def _run(
    check_id: str,
    method: str,
    inputs: dict[str, object],
    rtol: object,
    atol: object,
    compute: Callable[[], tuple[Pair, dict[str, object]]],
) -> OracleResult:
    """Validate tolerances, compute ``(expected, actual)``, judge, never raise."""
    evidence: dict[str, object] = {
        "inputs": {k: _safe(v) for k, v in inputs.items()},
        "method": method,
    }
    try:
        rtol_f = _number(rtol, "rtol", minimum=0.0)
        atol_f = _number(atol, "atol", minimum=0.0)
        (expected, actual), extra = compute()
    except _Indeterminate as exc:
        reason = str(exc)
    except (OverflowError, ZeroDivisionError, ValueError, ArithmeticError):
        reason = "computation overflowed or left its domain"
    else:
        exp_l = expected if isinstance(expected, list) else [expected]
        act_l = actual if isinstance(actual, list) else [actual]
        res_l = [a - e for a, e in zip(act_l, exp_l, strict=True)]
        tol_l = [atol_f + rtol_f * abs(e) for e in exp_l]
        if not all(math.isfinite(x) for x in (*exp_l, *act_l, *res_l, *tol_l)):
            reason = "expected, actual or residual is not finite"
        else:
            return _residual_verdict(
                evidence, extra, expected, actual, res_l, tol_l, rtol_f, atol_f, check_id, method
            )
    return OracleResult(
        check=check_id,
        status=Status.INDETERMINATE,
        evidence=evidence,
        reason=f"invalid argument: {reason}",
    )


def _int(value: object, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _Indeterminate(f"{field} must be an int >= {minimum}")
    return value


def _damped_motion(m, k, c, p0, q0, f, tt):
    wn, zeta = math.sqrt(k / m), c / (2 * math.sqrt(k * m))
    y0 = p0 - f / k  # displacement from the static equilibrium F/k
    if abs(zeta - 1) < CRITICAL_BAND:
        regime = "critical"
        y = math.exp(-wn * tt) * (y0 + (q0 + wn * y0) * tt)
    elif zeta < 1:
        regime, wd = "underdamped", wn * math.sqrt(1 - zeta**2)
        y = math.exp(-zeta * wn * tt) * (
            y0 * math.cos(wd * tt) + (q0 + zeta * wn * y0) / wd * math.sin(wd * tt)
        )
    else:
        regime, s = "overdamped", wn * math.sqrt(zeta**2 - 1)
        r1, r2 = -zeta * wn + s, -zeta * wn - s
        b = (q0 - r1 * y0) / (r2 - r1)
        y = (y0 - b) * math.exp(r1 * tt) + b * math.exp(r2 * tt)
    return y, regime, zeta, wn


def check_msd_response(
    *,
    mass: float,
    damping: float,
    stiffness: float,
    force: float,
    x0: float,
    v0: float,
    t: float,
    observed: float,
    rtol: float,
    atol: float,
) -> OracleResult:
    """Exact ``m x'' + c x' + k x = F`` (constant ``F``; 0 = free response) at time ``t``.

    Closed form for under-, critically (``|zeta-1| < 1e-9``) and over-damped cases,
    with ``x(0)=x0`` and ``x'(0)=v0``. Needs ``mass>0, stiffness>0, damping>=0, t>=0``.
    """

    def compute() -> tuple[Pair, dict[str, object]]:
        m = _number(mass, "mass")
        c = _number(damping, "damping", minimum=0.0)
        k = _number(stiffness, "stiffness")
        f, p0, q0 = _number(force, "force"), _number(x0, "x0"), _number(v0, "v0")
        tt, obs = _number(t, "t", minimum=0.0), _number(observed, "observed")
        if m <= 0 or k <= 0:
            raise _Indeterminate("mass and stiffness must be > 0")
        y, regime, zeta, wn = _damped_motion(m, k, c, p0, q0, f, tt)
        return (y + f / k, obs), {"regime": regime, "zeta": zeta, "omega_n": wn}

    inputs = dict(
        mass=mass,
        damping=damping,
        stiffness=stiffness,
        force=force,
        x0=x0,
        v0=v0,
        t=t,
        observed=observed,
    )
    return _run(MSD_CHECK_ID, "closed_form_msd", inputs, rtol, atol, compute)


def check_rc_response(
    *,
    resistance: float,
    capacitance: float,
    v_source: float,
    v0: float,
    t: float,
    observed: float,
    rtol: float,
    atol: float,
) -> OracleResult:
    """Exact RC voltage ``v(t) = Vs + (v0 - Vs) exp(-t/RC)``; ``v_source=0`` is discharge."""

    def compute() -> tuple[Pair, dict[str, object]]:
        r = _number(resistance, "resistance")
        c = _number(capacitance, "capacitance")
        vs, p0 = _number(v_source, "v_source"), _number(v0, "v0")
        tt, obs = _number(t, "t", minimum=0.0), _number(observed, "observed")
        if r <= 0 or c <= 0:
            raise _Indeterminate("resistance and capacitance must be > 0")
        return (vs + (p0 - vs) * math.exp(-tt / (r * c)), obs), {"tau": r * c}

    inputs = dict(
        resistance=resistance,
        capacitance=capacitance,
        v_source=v_source,
        v0=v0,
        t=t,
        observed=observed,
    )
    return _run(RC_CHECK_ID, "closed_form_rc", inputs, rtol, atol, compute)


def check_heat_mode(
    *,
    alpha: float,
    length: float,
    mode: int,
    amplitude: float,
    x: float,
    t: float,
    observed: float,
    rtol: float,
    atol: float,
) -> OracleResult:
    """Exact 1D heat Fourier mode, ``u_t = alpha u_xx``, ``u(0,t)=u(L,t)=0``.

    ``u(x,t) = A sin(n pi x / L) exp(-alpha (n pi / L)^2 t)``, ``n >= 1``, ``0 <= x <= L``.
    """

    def compute() -> tuple[Pair, dict[str, object]]:
        a, big_l = _number(alpha, "alpha"), _number(length, "length")
        n, amp = _int(mode, "mode", 1), _number(amplitude, "amplitude")
        xx, tt = _number(x, "x", minimum=0.0), _number(t, "t", minimum=0.0)
        obs = _number(observed, "observed")
        if a <= 0 or big_l <= 0:
            raise _Indeterminate("alpha and length must be > 0")
        if xx > big_l:
            raise _Indeterminate("x must be within [0, length]")
        k = n * math.pi / big_l
        return (amp * math.sin(k * xx) * math.exp(-a * k * k * tt), obs), {"wavenumber": k}

    inputs = dict(
        alpha=alpha, length=length, mode=mode, amplitude=amplitude, x=x, t=t, observed=observed
    )
    return _run(HEAT_CHECK_ID, "fourier_mode", inputs, rtol, atol, compute)


def _sample_points(points):
    if (
        isinstance(points, (str, bytes))
        or not isinstance(points, Sequence)
        or not 1 <= len(points) <= MAX_MMS_POINTS
    ):
        raise _Indeterminate(f"points must be a sequence of 1..{MAX_MMS_POINTS} pairs")
    pts = []
    for p in points:
        if isinstance(p, (str, bytes)) or not isinstance(p, Sequence) or len(p) != 2:
            raise _Indeterminate("each point must be an (x, t) pair")
        pts.append((_number(p[0], "x"), _number(p[1], "t")))
    return pts


def check_mms_heat_source(
    *,
    solution: str,
    source: str,
    alpha: float,
    points: Sequence[Sequence[float]],
    rtol: float,
    atol: float,
) -> OracleResult:
    """MMS for ``u_t = alpha u_xx + f``: does ``source`` equal ``u_t - alpha u_xx``?

    ``solution`` is the manufactured ``u(x, t)`` and ``source`` the claimed ``f(x, t)``,
    both SymPy-syntax strings over ``x`` and ``t``. The exact source is derived
    symbolically and compared at the explicit ``(x, t)`` ``points`` (1..1000).
    """

    def compute() -> tuple[Pair, dict[str, object]]:
        a = _number(alpha, "alpha")
        if a <= 0:
            raise _Indeterminate("alpha must be > 0")
        pts = _sample_points(points)
        xs, ts = sympy.Symbol("x", real=True), sympy.Symbol("t", real=True)
        made = {"x": xs, "t": ts}
        u, f = _parse(solution, "solution", made), _parse(source, "source", made)
        derived = sympy.diff(u, ts) - a * sympy.diff(u, xs, 2)
        subs = [{xs: sympy.Float(px, 30), ts: sympy.Float(pt, 30)} for px, pt in pts]
        expected = [_value(derived, s) for s in subs]
        actual = [_value(f, s) for s in subs]
        return (expected, actual), {
            "derived_source": _text(derived),
            "points": [list(p) for p in pts],
        }

    inputs = dict(
        solution=solution,
        source=source,
        alpha=alpha,
        n_points=len(points) if isinstance(points, Sequence) else None,
    )
    return _run(MMS_CHECK_ID, "manufactured_solution_symbolic", inputs, rtol, atol, compute)
