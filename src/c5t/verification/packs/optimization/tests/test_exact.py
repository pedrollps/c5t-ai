"""Closed forms: fixture numbers and gradients against finite differences."""

from __future__ import annotations

import math

import pytest

from c5t.verification.packs.optimization import exact

NOMINAL = {"m": 1.0, "k": 100.0, "d": 2.0, "x0": 1.0}


def test_fx_2nd_numbers():
    assert round(100 * exact.overshoot(0.7), 1) == 4.6
    assert round(100 * exact.overshoot(0.3), 1) == 37.2
    assert round(exact.zeta_for_overshoot(0.05), 3) == 0.690
    assert exact.overshoot(exact.zeta_for_overshoot(0.05)) == pytest.approx(0.05, rel=1e-12)


def test_fx_msd_numbers():
    assert exact.msd_zeta(NOMINAL) == pytest.approx(0.1)
    assert round(100 * exact.msd_overshoot(NOMINAL), 1) == 72.9
    assert exact.msd_t_peak(NOMINAL) == pytest.approx(math.pi / (10 * math.sqrt(0.99)))


@pytest.mark.parametrize(
    ("func", "grad"),
    [
        (exact.msd_overshoot, exact.msd_overshoot_grad),
        (exact.msd_t_peak, exact.msd_t_peak_grad),
    ],
)
@pytest.mark.parametrize("name", ["m", "k", "d", "x0"])
def test_gradients_match_central_differences(func, grad, name):
    h = 1e-6 * NOMINAL[name]
    up, down = dict(NOMINAL), dict(NOMINAL)
    up[name] += h
    down[name] -= h
    fd = (func(up) - func(down)) / (2 * h)
    assert grad(NOMINAL)[name] == pytest.approx(fd, rel=1e-6, abs=1e-12)


def test_overshoot_gradient_at_zero_damping():
    p = dict(NOMINAL, d=0.0)
    h = 1e-7
    fd = (exact.msd_overshoot(dict(p, d=h)) - 1.0) / h
    assert exact.msd_overshoot_grad(p)["d"] == pytest.approx(fd, rel=1e-5)


@pytest.mark.parametrize("bad", [1.0, -0.2, 1.5])
def test_overshoot_rejects_out_of_range(bad):
    with pytest.raises(ValueError):
        exact.overshoot(bad)


@pytest.mark.parametrize("bad", [0.0, 1.0, -0.2, 5.0])
def test_zeta_for_overshoot_rejects_out_of_range(bad):
    with pytest.raises(ValueError):
        exact.zeta_for_overshoot(bad)


def test_undamped_overshoot_is_one():
    assert exact.overshoot(0.0) == 1.0


def test_overdamped_has_no_peak_time():
    with pytest.raises(ValueError):
        exact.msd_t_peak(dict(NOMINAL, d=30.0))
