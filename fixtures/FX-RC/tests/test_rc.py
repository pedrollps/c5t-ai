import math

from rc import DT, C, R, lowpass, pole, tau, v_charge


def test_tau_is_one_second():
    assert math.isclose(tau(R, C), 1.0, rel_tol=1e-12)


def test_charge_after_one_tau_is_0_632():
    assert math.isclose(v_charge(1.0, R, C, 1.0), 1 - math.exp(-1), rel_tol=1e-12)
    assert round(v_charge(1.0, R, C, 1.0), 3) == 0.632


def test_pole_at_10_ms_is_0_99005():
    assert round(pole(DT, tau(R, C)), 5) == 0.99005


def test_filter_matches_charge_curve_after_one_tau():
    y = lowpass([1.0] * 100, DT, tau(R, C))
    assert abs(y[-1] - v_charge(1.0, R, C, 1.0)) < 1e-12
