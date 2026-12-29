"""Simulated peaks agree with the closed forms (the routes must be independent)."""

from __future__ import annotations

import math

import pytest

from c5t.verification.packs.optimization import exact
from c5t.verification.packs.optimization.result import ModelRunError
from c5t.verification.packs.optimization.solver import SolverSettings
from c5t.verification.packs.optimization.systems import msd_release, second_order_step

S = SolverSettings()


@pytest.mark.parametrize("zeta", [0.1, 0.3, 0.6901067305598217, 0.7, 0.95])
def test_second_order_overshoot(zeta):
    peak = second_order_step(zeta, 10.0, S)
    assert peak.overshoot == pytest.approx(exact.overshoot(zeta), rel=1e-8)
    assert peak.t_peak == pytest.approx(math.pi / (10.0 * math.sqrt(1 - zeta**2)), rel=1e-8)


def test_second_order_overshoot_does_not_depend_on_w_n():
    a = second_order_step(0.5, 10.0, S).overshoot
    b = second_order_step(0.5, 3.0, S).overshoot
    assert a == pytest.approx(b, rel=1e-8)


def test_second_order_without_overshoot():
    peak = second_order_step(1.2, 10.0, S)
    assert peak.overshoot == 0.0
    assert math.isinf(peak.t_peak)


def test_tiny_swing_below_floor_counts_as_none():
    """zeta = 0.99 overshoots by about 3e-10, below PEAK_FLOOR, so it reads as none."""
    assert second_order_step(0.99, 10.0, S).overshoot == 0.0


def test_msd_release_matches_fixture():
    peak = msd_release(1.0, 100.0, 2.0, 1.0, S)
    assert round(100 * peak.overshoot, 1) == 72.9
    p = {"m": 1.0, "k": 100.0, "d": 2.0}
    assert peak.overshoot == pytest.approx(exact.msd_overshoot(p), rel=1e-8)
    assert peak.t_peak == pytest.approx(exact.msd_t_peak(p), rel=1e-8)


def test_msd_negative_release_and_scale():
    a = msd_release(2.0, 50.0, 1.0, 1.0, S)
    b = msd_release(2.0, 50.0, 1.0, -3.0, S)
    assert a.overshoot == pytest.approx(b.overshoot, rel=1e-8)
    assert a.t_peak == pytest.approx(b.t_peak, rel=1e-8)


def test_msd_undamped_conserves_amplitude():
    assert msd_release(1.0, 100.0, 0.0, 1.0, S).overshoot == pytest.approx(1.0, rel=1e-8)


def test_msd_overdamped_raises():
    with pytest.raises(ModelRunError):
        msd_release(1.0, 100.0, 30.0, 1.0, S)


@pytest.mark.parametrize(("m", "k", "x0"), [(0.0, 1.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 0.0)])
def test_msd_rejects_bad_parameters(m, k, x0):
    with pytest.raises(ValueError):
        msd_release(m, k, 0.1, x0, S)


def test_second_order_rejects_bad_w_n():
    with pytest.raises(ValueError):
        second_order_step(0.5, 0.0, S)


def test_solver_settings():
    assert S.tightened().rtol == pytest.approx(S.rtol / 10)
    with pytest.raises(ValueError):
        SolverSettings.from_dict({"rtol": 0})
    with pytest.raises(ValueError):
        SolverSettings.from_dict({"max_step": 1})
