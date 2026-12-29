"""Convergence of a model under three step refinements.

:func:`check_convergence` takes the errors of one declared smooth model at
``dt``, ``dt/2`` and ``dt/4`` and compares the observed order with the declared
``expected_order``. The pairwise orders are ``log2(e_i / e_{i+1})`` and the
observed order is their mean, so the result is deterministic. It passes when
``abs(observed - expected) <= atol + rtol * abs(expected)``.

Verdicts:

* ``FAIL``: the errors do not strictly decrease, or (smooth regime) the order
  is wrong. The explicit ``regime="non_smooth"`` mode checks only the decrease
  and claims no order.
* ``INDETERMINATE``: malformed/NaN/bool input, fewer or more than three
  refinements, steps that are not a halving sequence, steps outside the declared
  ``validity_domain``, or an error of zero (``log`` undefined). Never ``PASS``.

Limits: three refinements only, ratio exactly 2, errors are magnitudes supplied
by the caller (nothing is simulated here); asymptotic range and smoothness are
declared by the caller, not verified.
"""

from __future__ import annotations

import itertools
import math

from c5t.verification.packs.common import OracleResult, Status

from .energy import _as_finite, _safe_repr

__all__ = ["CONVERGENCE_CHECK_ID", "check_convergence"]

#: Dotted id the convergence check reports under.
CONVERGENCE_CHECK_ID = "numerics.convergence"


def _numbers(raw: object, count: int) -> tuple[list[float] | None, str | None]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        return None, "not a sequence"
    if len(raw) != count:
        return None, f"expected {count} values, got {len(raw)}"
    out = []
    for item in raw:
        number, error = _as_finite(item)
        if number is None:
            return None, error
        out.append(number)
    return out, None


def _refinement_series(steps, errors, validity_domain, regime, bad):
    h, err = _numbers(steps, 3)
    if h is None:
        bad.append(f"steps: {err}")
    e, err = _numbers(errors, 3)
    if e is None:
        bad.append(f"errors: {err}")
    dom, err = _numbers(validity_domain, 2)
    if dom is None:
        bad.append(f"validity_domain: {err}")
    if regime not in ("smooth", "non_smooth"):
        bad.append("regime: must be 'smooth' or 'non_smooth'")
    return h, e, dom


def _order_arguments(expected_order, rtol, atol, regime, bad):
    scalars = {}
    order_args = (("expected_order", expected_order), ("rtol", rtol), ("atol", atol))
    if regime == "non_smooth":
        bad += [f"{n}: not allowed in non_smooth regime" for n, r in order_args if r is not None]
        order_args = ()
    return scalars, order_args


def _read_order(order_args, scalars, bad):
    for name, raw in order_args:
        number, err = _as_finite(raw)
        if number is not None and (name != "expected_order" and number < 0):
            err = "negative tolerance"
        if number is not None and name == "expected_order" and number <= 0:
            err = "must be positive"
        if err:
            bad.append(f"{name}: {err}")
        else:
            scalars[name] = number


def _validate_steps(h, dom, ev, result):
    if dom[0] > dom[1] or any(not dom[0] <= x <= dom[1] for x in h):
        return result(Status.INDETERMINATE, "steps outside the validity domain", ev)
    if h[0] <= 0 or not all(
        math.isclose(a / b, 2.0, rel_tol=1e-9) for a, b in itertools.pairwise(h)
    ):
        return result(Status.INDETERMINATE, "steps are not a positive dt, dt/2, dt/4 sequence", ev)
    return None


def _smooth_order(e, scalars, ev, result):
    pairwise = [math.log2(a / b) for a, b in itertools.pairwise(e)]
    observed = math.fsum(pairwise) / 2
    expected = scalars["expected_order"]
    tolerance = scalars["atol"] + scalars["rtol"] * abs(expected)
    ev |= {"pairwise_orders": pairwise, "observed_order": observed, "tolerance": tolerance}
    if not (math.isfinite(observed) and math.isfinite(tolerance)):
        return result(Status.INDETERMINATE, "order or tolerance overflowed", ev)
    tol = {"rtol": scalars["rtol"], "atol": scalars["atol"]}
    if abs(observed - expected) <= tolerance:
        return result(Status.PASS, None, ev, observed, tol)
    return result(
        Status.FAIL,
        f"observed order {observed:.6g} differs from expected {expected:.6g} "
        f"beyond tolerance {tolerance:.6g}",
        ev,
        observed,
        tol,
    )


def _order_verdict(regime, e, result, ev, scalars):
    smooth = regime == "smooth"
    if any(x < 0 or (smooth and x == 0) for x in e):
        return result(Status.INDETERMINATE, "errors must be positive (smooth) or >= 0", ev)

    if not (e[0] > e[1] > e[2]):
        return result(Status.FAIL, "error does not decrease under refinement", ev)
    if not smooth:
        return result(Status.PASS, None, ev)
    return _smooth_order(e, scalars, ev, result)


def _refinement_inputs(regime, steps, errors, expected_order, validity_domain, rtol, atol):
    evidence: dict[str, object] = {
        "regime": _safe_repr(regime),
        "steps": _safe_repr(steps),
        "errors": _safe_repr(errors),
        "expected_order": _safe_repr(expected_order),
        "validity_domain": _safe_repr(validity_domain),
        "rtol": _safe_repr(rtol),
        "atol": _safe_repr(atol),
    }
    return evidence


def check_convergence(
    *,
    steps: object,
    errors: object,
    validity_domain: object,
    regime: object,
    expected_order: object = None,
    rtol: object = None,
    atol: object = None,
) -> OracleResult:
    """Check the convergence of ``errors`` at ``steps`` = (dt, dt/2, dt/4).

    ``validity_domain`` is ``(lo, hi)``: every step must lie inside it.
    ``regime`` is required and explicit: ``"smooth"`` (strict: observed order
    must match ``expected_order``) or ``"non_smooth"`` (dry friction, deadband,
    saturation, switching: only checks the error falls at each refinement; no
    order is claimed, so ``expected_order``/``rtol``/``atol`` must be ``None``).
    """

    def result(status, reason, evidence, value=None, tol=None):
        return OracleResult(
            check=CONVERGENCE_CHECK_ID,
            status=status,
            value=value,
            tolerance=tol,
            evidence=evidence,
            reason=reason,
        )

    evidence = _refinement_inputs(
        regime, steps, errors, expected_order, validity_domain, rtol, atol
    )
    bad = []
    h, e, dom = _refinement_series(steps, errors, validity_domain, regime, bad)
    scalars, order_args = _order_arguments(expected_order, rtol, atol, regime, bad)
    _read_order(order_args, scalars, bad)
    if bad:
        return result(Status.INDETERMINATE, "invalid argument(s): " + "; ".join(bad), evidence)

    if not (h is not None and e is not None and dom is not None):
        raise AssertionError("validated inputs missing or invalid")
    ev: dict[str, object] = {"regime": regime, "steps": h, "errors": e, "validity_domain": dom}
    ev |= scalars
    problem = _validate_steps(h, dom, ev, result)
    if problem is not None:
        return problem
    return _order_verdict(regime, e, result, ev, scalars)
