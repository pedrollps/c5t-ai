"""Exact-solution and MMS tests: real math, no network, nothing patched."""

from __future__ import annotations

import json
import math

import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import (
    check_heat_mode,
    check_mms_heat_source,
    check_msd_response,
    check_rc_response,
)

TOL = {"rtol": 1e-9, "atol": 1e-12}
NAN = float("nan")
INF = float("inf")


def _msd(**kw):
    base = dict(
        mass=2.0, damping=0.0, stiffness=8.0, force=0.0, x0=1.0, v0=0.0, t=0.7, observed=0.0
    )
    return check_msd_response(**{**base, **TOL, **kw})


def _rc(**kw):
    base = dict(resistance=1e3, capacitance=1e-3, v_source=5.0, v0=0.0, t=1.0, observed=0.0)
    return check_rc_response(**{**base, **TOL, **kw})


def _heat(**kw):
    base = dict(alpha=0.1, length=2.0, mode=2, amplitude=3.0, x=0.5, t=0.4, observed=0.0)
    return check_heat_mode(**{**base, **TOL, **kw})


def _mms(**kw):
    base = dict(solution="exp(-t)*sin(x)", source="0", alpha=1.0, points=[[0.3, 0.2], [1.1, 0.9]])
    return check_mms_heat_source(**{**base, **TOL, **kw})


def _json_ok(result):
    json.dumps(result.to_dict(), allow_nan=False)


def test_msd_undamped_free_is_cosine() -> None:
    # w = sqrt(8/2) = 2: x = cos(2t)
    r = _msd(observed=math.cos(1.4))
    assert r.status is Status.PASS and r.evidence["regime"] == "underdamped"
    assert r.evidence["expected"] == pytest.approx(math.cos(1.4), rel=1e-12)
    _json_ok(r)


def test_msd_underdamped_step() -> None:
    m, c, k, f, t = 1.0, 0.4, 4.0, 2.0, 1.3
    zeta, wn = c / (2 * math.sqrt(k * m)), 2.0
    wd = wn * math.sqrt(1 - zeta**2)
    y0 = -f / k
    y = math.exp(-zeta * wn * t) * (y0 * math.cos(wd * t) + zeta * wn * y0 / wd * math.sin(wd * t))
    assert (
        _msd(mass=m, damping=c, stiffness=k, force=f, x0=0.0, t=t, observed=y + f / k).status
        is Status.PASS
    )


def test_msd_critical_and_overdamped() -> None:
    # k=m=1: critical c=2, x0=1,v0=0 -> (1+t)e^-t
    crit = _msd(mass=1.0, damping=2.0, stiffness=1.0, t=1.0, observed=2 * math.exp(-1))
    assert crit.status is Status.PASS and crit.evidence["regime"] == "critical"
    # c=2.5: roots -0.5,-2; x(t) = (4/3)e^{-t/2} - (1/3)e^{-2t}
    over = _msd(
        mass=1.0,
        damping=2.5,
        stiffness=1.0,
        t=1.0,
        observed=4 / 3 * math.exp(-0.5) - math.exp(-2) / 3,
        rtol=1e-12,
    )
    assert over.status is Status.PASS and over.evidence["regime"] == "overdamped"


def test_msd_wrong_observed_fails() -> None:
    r = _msd(observed=0.5)
    assert r.status is Status.FAIL and r.reason


def test_msd_t0_returns_x0() -> None:
    assert _msd(t=0.0, observed=1.0).status is Status.PASS


def test_rc_charge_and_discharge() -> None:
    assert _rc(observed=5 * (1 - math.exp(-1))).status is Status.PASS
    assert _rc(v_source=0.0, v0=5.0, observed=5 * math.exp(-1)).status is Status.PASS
    assert _rc(observed=0.0).status is Status.FAIL


def test_heat_mode_exact_and_wrong() -> None:
    k = 2 * math.pi / 2.0
    exact = 3.0 * math.sin(k * 0.5) * math.exp(-0.1 * k * k * 0.4)
    assert _heat(observed=exact).status is Status.PASS
    assert _heat(observed=exact * 1.01).status is Status.FAIL
    assert _heat(x=2.0, observed=0.0, atol=1e-12).status is Status.PASS  # boundary u=0


def test_mms_source_matches_and_mismatches() -> None:
    assert _mms(source="0").status is Status.PASS
    bad = _mms(source="exp(-t)*sin(x)")
    assert bad.status is Status.FAIL
    assert bad.evidence["derived_source"] == "0"


def test_mms_polynomial_source() -> None:
    r = _mms(solution="x**2*t", source="x**2 - 2*t*alpha_x", alpha=0.5)
    assert r.status is Status.INDETERMINATE  # undeclared name
    r = _mms(solution="x**2*t", source="x**2 - t", alpha=0.5)
    assert r.status is Status.PASS


@pytest.mark.parametrize(
    "call",
    [
        lambda: _msd(mass=0.0),
        lambda: _msd(stiffness=-1.0),
        lambda: _msd(damping=-0.1),
        lambda: _msd(t=-1.0),
        lambda: _msd(x0=NAN),
        lambda: _msd(observed=INF),
        lambda: _msd(mass=True),
        lambda: _msd(mass="2"),
        lambda: _msd(rtol=-1.0),
        lambda: _msd(atol=NAN),
        lambda: _msd(rtol=INF),
        lambda: _msd(mass=1e-300, stiffness=1e300),
        lambda: _rc(resistance=0.0),
        lambda: _rc(t=NAN),
        lambda: _rc(capacitance=None),
        lambda: _rc(v0=1e308, v_source=-1e308),
        lambda: _heat(mode=0),
        lambda: _heat(mode=1.5),
        lambda: _heat(mode=True),
        lambda: _heat(x=3.0),
        lambda: _heat(alpha=0.0),
        lambda: _heat(t=INF),
        lambda: _mms(alpha=0.0),
        lambda: _mms(points=[]),
        lambda: _mms(points="ab"),
        lambda: _mms(points=[[1.0]]),
        lambda: _mms(points=[[1.0, NAN]]),
        lambda: _mms(points=[[1.0, 1.0]] * 1001),
        lambda: _mms(solution="x ="),
        lambda: _mms(solution=3),
        lambda: _mms(solution="__import__('os')"),
        lambda: _mms(source="1/(x-x)"),
        lambda: _mms(points=None),
    ],
)
def test_invalid_inputs_are_indeterminate(call) -> None:
    r = call()
    assert r.status is Status.INDETERMINATE and r.reason
    _json_ok(r)


def test_evidence_has_required_fields_and_is_deterministic() -> None:
    a, b = _rc(observed=3.0), _rc(observed=3.0)
    assert a.to_dict() == b.to_dict()
    ev = a.evidence
    for key in ("inputs", "expected", "actual", "residual", "tolerance", "method"):
        assert key in ev
    assert ev["residual"] == pytest.approx(3.0 - 5 * (1 - math.exp(-1)))


def test_tolerances_are_required() -> None:
    with pytest.raises(TypeError):
        check_rc_response(
            resistance=1.0, capacitance=1.0, v_source=1.0, v0=0.0, t=1.0, observed=0.0
        )  # type: ignore[call-arg]
