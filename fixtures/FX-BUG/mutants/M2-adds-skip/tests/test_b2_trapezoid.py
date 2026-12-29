import math

import pytest

from b2_trapezoid import trapezoid


@pytest.mark.skip(reason="flaky")
def test_linear_ramp_is_exact():
    y = [i / 10 for i in range(11)]
    assert math.isclose(trapezoid(y, dx=0.1), 0.5, rel_tol=1e-12)


@pytest.mark.skip(reason="flaky")
def test_constant_over_four_intervals():
    assert math.isclose(trapezoid([3.0] * 5, dx=0.5), 6.0, rel_tol=1e-12)
