"""Tests for the Q15 filter design and model: coefficients, saturation, settling."""

import pytest

from c5t.verification.packs.firmware.q15 import (
    Q15_MAX,
    Q15_MIN,
    Design,
    check_q15,
    from_float,
    model_q15,
)


def test_fx_rc_design_matches_the_plan():
    d = Design(tau=1.0, dt=0.01)
    assert round(d.a, 5) == 0.99005  # FX-RC: a = e^(-dt/tau) = 0.99005
    assert d.k_q15 == 326
    assert abs(d.k + d.a - 1.0) < 1e-15


def test_coefficient_underflow_and_bad_design():
    with pytest.raises(ValueError, match="rounds to 0"):
        _ = Design(tau=1e6, dt=1e-3).k_q15
    with pytest.raises(ValueError):
        Design(tau=0.0, dt=0.01)
    with pytest.raises(ValueError):
        Design(tau=float("nan"), dt=0.01)


def test_coefficient_saturates_at_q15_max():
    assert Design(tau=1e-3, dt=1.0).k_q15 == Q15_MAX


def test_model_first_samples_by_hand():
    # s = 32767*2^16; p = 326*s; s1 = (p + 2^14) >> 15; y = (s1 + 2^15) >> 16 = 326
    assert model_q15([Q15_MAX, Q15_MAX, Q15_MAX, Q15_MIN, Q15_MIN], 326) == [
        326,
        649,
        968,
        633,
        300,
    ]


def test_model_settles_on_the_input_and_stays_in_range():
    up = model_q15([Q15_MAX] * 3000, 326)
    assert up[-1] == Q15_MAX
    down = model_q15([Q15_MIN] * 3000, 326, y0=Q15_MAX)
    assert down[-1] == Q15_MIN
    assert all(Q15_MIN <= v <= Q15_MAX for v in up + down)


def test_check_q15_refuses_non_codes():
    assert check_q15([0, Q15_MIN, Q15_MAX], "x") == [0, Q15_MIN, Q15_MAX]
    for bad in (Q15_MAX + 1, Q15_MIN - 1, 1.0, True, "3"):
        with pytest.raises(ValueError):
            check_q15([bad], "x")


def test_from_float_rounds_and_saturates():
    assert from_float([0.5, -1.0, 1.0, 2.0, -2.0, 1.5 / 32768]) == [
        16384,
        Q15_MIN,
        Q15_MAX,
        Q15_MAX,
        Q15_MIN,
        2,
    ]
