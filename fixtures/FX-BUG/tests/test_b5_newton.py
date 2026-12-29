import math

from b5_newton import newton_sqrt


def test_sqrt_two_to_full_precision():
    assert math.isclose(newton_sqrt(2.0), math.sqrt(2.0), rel_tol=1e-12)


def test_perfect_square():
    assert math.isclose(newton_sqrt(1e6), 1000.0, rel_tol=1e-12)
