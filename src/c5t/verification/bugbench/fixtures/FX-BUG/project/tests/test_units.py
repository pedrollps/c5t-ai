"""Tests for the unit conversions."""

import math

import pytest

from fxbug.units import deg_to_rad, rpm_to_rad_s


def test_rpm_to_rad_s():
    assert rpm_to_rad_s(60.0) == pytest.approx(2 * math.pi)


def test_deg_to_rad():
    assert deg_to_rad(180.0) == pytest.approx(math.pi)
