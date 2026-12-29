"""Deterministic property tests for the energy and exact-solution invariants (ADR-0032 s.4).

Every test shares one budget: ``derandomize=True`` (no random seed to record),
``database=None`` (no example replay between runs), an explicit example count and
no deadline (wall time must not decide a verdict). Hypothesis is a dev dependency;
if it is missing this module fails to import, loudly, instead of skipping.
"""

from __future__ import annotations

import math

import hypothesis
from hypothesis import given, settings
from hypothesis import strategies as st

from c5t.verification.packs.common import Status
from c5t.verification.packs.phys import (
    check_convergence,
    check_energy_balance,
    check_heat_mode,
    check_mms_heat_source,
    check_msd_response,
    check_power_balance,
    check_rc_response,
)

BUDGET = settings(derandomize=True, database=None, max_examples=200, deadline=None)
BIG = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False)
POS = st.floats(min_value=1e-3, max_value=1e3, allow_nan=False, allow_infinity=False)


def test_budget_is_pinned():
    assert BUDGET.derandomize and BUDGET.database is None and BUDGET.max_examples == 200
    assert hypothesis.__version__  # recorded by the caller in the receipt


@BUDGET
@given(BIG, BIG, BIG)
def test_energy_conserved_exactly_passes(initial, e_in, e_out):
    final = initial + e_in - e_out
    r = check_energy_balance(
        initial=initial, energy_in=e_in, energy_out=e_out, final=final, rtol=0.0, atol=0.0
    )
    assert r.status is Status.PASS and r.value == 0.0


@BUDGET
@given(BIG, BIG, BIG, st.floats(min_value=1.0, max_value=1e3), st.sampled_from([-1.0, 1.0]))
def test_energy_created_or_destroyed_fails(initial, e_in, e_out, gap, sign):
    final = initial + e_in - e_out + sign * gap
    r = check_energy_balance(
        initial=initial, energy_in=e_in, energy_out=e_out, final=final, rtol=0.0, atol=1e-3
    )
    assert r.status is Status.FAIL


@BUDGET
@given(BIG, BIG, BIG)
def test_power_conserved_exactly_passes(p_in, p_out, _unused):
    r = check_power_balance(
        power_in=p_in, power_out=p_out, d_energy_dt=p_in - p_out, rtol=0.0, atol=0.0
    )
    assert r.status is Status.PASS


@BUDGET
@given(BIG, BIG, st.floats(min_value=1e-6, max_value=1e-3))
def test_energy_tolerance_is_monotone(initial, e_in, eps):
    """Loosening atol never turns PASS into FAIL; the verdict flips once."""
    final = initial + e_in + eps
    verdicts = [
        check_energy_balance(
            initial=initial, energy_in=e_in, energy_out=0.0, final=final, rtol=0.0, atol=a
        ).status
        for a in (0.0, 1e-2, 1.0)
    ]
    assert verdicts[1:] == [Status.PASS, Status.PASS]
    assert verdicts[0] in (Status.PASS, Status.FAIL)


@BUDGET
@given(POS, POS, POS, POS)
def test_rc_discharge_exact_passes_and_stays_in_envelope(r, c, v0, t):
    observed = v0 * math.exp(-t / (r * c))
    res = check_rc_response(
        resistance=r, capacitance=c, v_source=0.0, v0=v0, t=t, observed=observed,
        rtol=1e-12, atol=0.0,
    )  # fmt: skip
    assert res.status is Status.PASS
    assert 0.0 <= observed <= v0  # discharge never gains energy


@BUDGET
@given(POS, POS, POS, POS)
def test_rc_wrong_response_fails(r, c, v0, t):
    expected = v0 * math.exp(-t / (r * c))
    res = check_rc_response(
        resistance=r, capacitance=c, v_source=0.0, v0=v0, t=t, observed=expected + 2.0 * v0,
        rtol=1e-9, atol=0.0,
    )  # fmt: skip
    assert res.status is Status.FAIL


@BUDGET
@given(st.floats(min_value=0.5, max_value=4.0), st.floats(min_value=1e-3, max_value=1.0))
def test_convergence_synthetic_order_recovered(order, c):
    h = [0.1, 0.05, 0.025]
    errors = [c * x**order for x in h]
    r = check_convergence(
        steps=h, errors=errors, validity_domain=(0.01, 0.2), regime="smooth",
        expected_order=order, rtol=1e-6, atol=0.0,
    )  # fmt: skip
    assert r.status is Status.PASS


# --- msd / heat / mms (ADR-0032 s.4): closed-form solutions, equilibrium, bounds ---
MASS = st.floats(min_value=0.1, max_value=10.0)
STIFF = st.floats(min_value=0.1, max_value=100.0)
DAMP_RATIO = st.floats(min_value=0.0, max_value=3.0)  # zeta: under, critical and over damped
SMALL = st.floats(min_value=-10.0, max_value=10.0)
TIME = st.floats(min_value=0.0, max_value=5.0)
UNIT = st.floats(min_value=0.0, max_value=1.0)


def _msd(m, k, zeta, f, x0, v0, t, observed):
    return check_msd_response(
        mass=m, damping=2.0 * zeta * math.sqrt(k * m), stiffness=k, force=f, x0=x0, v0=v0,
        t=t, observed=observed, rtol=0.0, atol=1e-9,
    )  # fmt: skip


@BUDGET
@given(MASS, STIFF, SMALL, SMALL, TIME)
def test_msd_undamped_matches_harmonic_solution(m, k, x0, v0, t):
    w = math.sqrt(k / m)
    obs = x0 * math.cos(w * t) + v0 / w * math.sin(w * t)
    assert _msd(m, k, 0.0, 0.0, x0, v0, t, obs).status is Status.PASS


@BUDGET
@given(MASS, STIFF, DAMP_RATIO, SMALL, TIME)
def test_msd_static_equilibrium_is_stationary(m, k, zeta, f, t):
    """Starting at rest at F/k stays there for every damping regime."""
    eq = f / k
    assert _msd(m, k, zeta, f, eq, 0.0, t, eq).status is Status.PASS
    assert _msd(m, k, zeta, f, eq, 0.0, t, eq + 1.0).status is Status.FAIL


@BUDGET
@given(MASS, STIFF, DAMP_RATIO, SMALL, SMALL, TIME)
def test_msd_free_response_respects_energy_bound(m, k, zeta, x0, v0, t):
    """Free motion never exceeds sqrt(2 E0 / k): a larger observation must FAIL."""
    bound = math.sqrt((m * v0 * v0 + k * x0 * x0) / k)
    for obs in (bound + 1.0, -bound - 1.0):
        assert _msd(m, k, zeta, 0.0, x0, v0, t, obs).status is Status.FAIL


@BUDGET
@given(MASS, STIFF, SMALL, SMALL, SMALL)
def test_msd_t0_returns_initial_displacement(m, k, x0, v0, zeta_f):
    zeta = abs(zeta_f) / 4.0
    assert _msd(m, k, zeta, 0.0, x0, v0, 0.0, x0).status is Status.PASS


@BUDGET
@given(
    POS,
    st.floats(min_value=1.0, max_value=10.0),
    st.integers(1, 5),
    st.floats(1.0, 100.0),
    UNIT,
    TIME,
)
def test_heat_mode_exact_and_bounded(alpha, length, n, amp, xf, t):
    x = xf * length
    kk = n * math.pi / length
    obs = amp * math.sin(kk * x) * math.exp(-alpha * kk * kk * t)
    kw = dict(alpha=alpha, length=length, mode=n, amplitude=amp, x=x, t=t)
    assert check_heat_mode(**kw, observed=obs, rtol=1e-12, atol=1e-12).status is Status.PASS
    assert abs(obs) <= amp  # maximum principle
    over = check_heat_mode(**kw, observed=1.5 * amp, rtol=1e-9, atol=1e-9)
    assert over.status is Status.FAIL


@BUDGET
@given(
    POS, st.floats(min_value=1.0, max_value=10.0), st.integers(1, 5), st.floats(1.0, 100.0), TIME
)
def test_heat_mode_boundaries_stay_zero(alpha, length, n, amp, t):
    for x in (0.0, length):
        r = check_heat_mode(
            alpha=alpha, length=length, mode=n, amplitude=amp, x=x, t=t, observed=0.0,
            rtol=0.0, atol=1e-9,
        )  # fmt: skip
        assert r.status is Status.PASS


@BUDGET
@given(POS, st.floats(min_value=1.0, max_value=10.0), st.floats(1.0, 100.0), TIME, TIME)
def test_heat_mode_decays_monotonically(alpha, length, amp, t1, t2):
    """At the mode peak |u| never grows with time, and the later value is accepted."""
    t1, t2 = sorted((t1, t2))
    x = length / 2.0  # n=1 peak
    kk = math.pi / length
    u1, u2 = (amp * math.exp(-alpha * kk * kk * t) for t in (t1, t2))
    assert u2 <= u1 + 1e-12
    r = check_heat_mode(
        alpha=alpha, length=length, mode=1, amplitude=amp, x=x, t=t2, observed=u2,
        rtol=1e-12, atol=1e-12,
    )  # fmt: skip
    assert r.status is Status.PASS


@BUDGET
@given(POS, st.floats(min_value=-5.0, max_value=5.0), UNIT, UNIT)
def test_mms_exact_source_passes_and_perturbed_fails(alpha, c, x, t):
    pts = [[3.0 * x, 3.0 * t]]
    sol = f"{c!r}*exp(-t)*sin(x)"
    src = f"({alpha!r} - 1)*{c!r}*exp(-t)*sin(x)"
    ok = check_mms_heat_source(
        solution=sol, source=src, alpha=alpha, points=pts, rtol=1e-9, atol=1e-9
    )
    assert ok.status is Status.PASS
    bad = check_mms_heat_source(
        solution=sol, source=f"{src} + 1", alpha=alpha, points=pts, rtol=1e-9, atol=1e-9
    )
    assert bad.status is Status.FAIL


@BUDGET
@given(POS, st.floats(min_value=0.5, max_value=5.0), st.integers(1, 4), UNIT, UNIT)
def test_mms_homogeneous_fourier_mode_needs_no_source(alpha, length, n, x, t):
    kk = n * math.pi / length
    r = check_mms_heat_source(
        solution=f"sin({kk!r}*x)*exp(-{alpha * kk * kk!r}*t)", source="0", alpha=alpha,
        points=[[x * length, t]], rtol=0.0, atol=1e-9,
    )  # fmt: skip
    assert r.status is Status.PASS
