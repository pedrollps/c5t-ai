import math

from pendulum import DERIVATION, G, L, period


def agm(a, b):
    while abs(a - b) > 1e-15:
        a, b = (a + b) / 2, math.sqrt(a * b)
    return a


def test_small_angle_period_is_2_006_s():
    assert round(period(L, G), 3) == 2.006


def test_period_error_of_the_approximation_at_0_1_rad_is_0_06_percent():
    exact = period(L, G) / agm(1.0, math.cos(0.1 / 2))  # large-amplitude period, amplitude 0.1
    assert round(100 * (exact / period(L, G) - 1), 2) == 0.06


def test_sin_approximation_error_on_its_domain():
    lo, hi = DERIVATION[1]["domain"]["theta"]
    assert (lo, hi) == (-0.1, 0.1)
    assert abs(hi - math.sin(hi)) / abs(hi) < 2e-3


def test_steps_chain():
    assert all(a["to"] == b["from"] for a, b in zip(DERIVATION, DERIVATION[1:]))
