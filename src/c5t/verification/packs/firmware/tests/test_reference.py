"""Tests that the ideal reference matches the closed-form step and impulse answers."""

import math

from c5t.verification.packs.firmware import reference
from c5t.verification.packs.firmware.q15 import Design

FX = Design(1.0, 0.01)


def test_ideal_matches_closed_step_and_fx_rc():
    ideal = reference.ideal([1.0] * 500, FX)
    closed = reference.closed_step(500, 1.0, FX)
    assert max(abs(a - b) for a, b in zip(ideal, closed, strict=True)) < 1e-13
    assert abs(closed[99] - (1 - math.exp(-1))) < 1e-15  # v(tau)/V = 0.632
    assert round(closed[99], 3) == 0.632


def test_ideal_matches_closed_step_from_a_start_value():
    ideal = reference.ideal([-0.5] * 300, FX, y0=0.25)
    closed = reference.closed_step(300, -0.5, FX, y0=0.25)
    assert max(abs(a - b) for a, b in zip(ideal, closed, strict=True)) < 1e-13


def test_ideal_matches_closed_impulse():
    ideal = reference.ideal([0.75] + [0.0] * 299, FX)
    closed = reference.closed_impulse(300, 0.75, FX)
    assert max(abs(a - b) for a, b in zip(ideal, closed, strict=True)) < 1e-15
