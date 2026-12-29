"""Tests for the RC helpers (FX-RC numbers: 10 kOhm, 100 uF, dt 10 ms)."""

import math

import pytest

from fxbug.rc import discrete_pole, step_fraction, tau


def test_tau():
    assert tau(10e3, 100e-6) == pytest.approx(1.0)


def test_discrete_pole():
    assert discrete_pole(1.0, 0.01) == pytest.approx(0.99005, abs=1e-5)


def test_step_fraction_at_tau():
    assert step_fraction(1.0, 1.0) == pytest.approx(1 - math.exp(-1))
