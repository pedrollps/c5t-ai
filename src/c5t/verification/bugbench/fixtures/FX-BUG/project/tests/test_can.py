"""Tests for the CAN field decoding."""

import pytest

from fxbug.can import scaled, signed


def test_signed_12_bit():
    assert signed(0x7FF, 12) == 2047
    assert signed(0x800, 12) == -2048
    assert signed(0xFFF, 12) == -1


def test_too_wide():
    with pytest.raises(ValueError, match="does not fit"):
        signed(0x1000, 12)


def test_scaled():
    assert scaled(100, 0.1, -40.0) == pytest.approx(-30.0)
