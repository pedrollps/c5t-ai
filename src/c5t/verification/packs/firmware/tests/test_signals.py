"""Tests for the test signals: Q15, named, repeatable, covering the rails."""

from itertools import pairwise

import pytest

from c5t.verification.packs.firmware.hashing import value_sha256
from c5t.verification.packs.firmware.q15 import Q15_MAX, Q15_MIN, Design
from c5t.verification.packs.firmware.signals import SIGNALS, make

FX = Design(1.0, 0.01)


def test_every_signal_is_q15_and_named():
    for name, build in SIGNALS.items():
        sig = build(FX)
        assert sig.name == name
        assert sig.x
        assert all(isinstance(v, int) and Q15_MIN <= v <= Q15_MAX for v in sig.x)


def test_signals_are_deterministic():
    first = {n: make([n], FX)[0].x for n in SIGNALS}
    again = {n: make([n], FX)[0].x for n in SIGNALS}
    assert value_sha256(first) == value_sha256(again)


def test_noise_covers_both_rails_region_and_saturation_hits_both_edges():
    noise = make(["noise"], FX)[0].x
    assert min(noise) < -30000 and max(noise) > 30000
    sat = make(["saturation"], FX)[0].x
    assert Q15_MIN in sat and Q15_MAX in sat
    assert any(a == Q15_MAX and b == Q15_MIN for a, b in pairwise(sat))


def test_fx_rc_lengths():
    assert len(make(["step"], FX)[0].x) == 1000  # 10 tau
    assert len(make(["impulse"], FX)[0].x) == 600  # 6 tau


def test_unknown_signal():
    with pytest.raises(ValueError, match="unknown signals"):
        make(["ramp"], FX)
