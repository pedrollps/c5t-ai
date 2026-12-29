import math

from b1_filter import lowpass, smoothing_factor


def test_smoothing_factor_is_exp_minus_dt_over_tau():
    assert math.isclose(smoothing_factor(dt=0.01, tau=1.0), math.exp(-0.01), rel_tol=1e-12)


def test_small_step_is_accepted():
    assert math.isclose(smoothing_factor(dt=0.001, tau=1.0), math.exp(-0.001), rel_tol=1e-12)


def test_step_response_after_one_tau_is_1_minus_e_inv():
    y = lowpass([1.0] * 100, dt=0.01, tau=1.0)
    assert abs(y[-1] - (1.0 - math.exp(-1.0))) < 1e-9
