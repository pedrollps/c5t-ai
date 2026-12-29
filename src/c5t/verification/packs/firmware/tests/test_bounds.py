"""The bound is derived, so it must hold for the bit-exact model on any input, and
it must still be tight enough that a coefficient off by a couple of codes breaks it."""

import pytest

from c5t.verification.packs.firmware import bounds, reference
from c5t.verification.packs.firmware.q15 import LSB, Q15_MAX, Design, model_q15, to_float
from c5t.verification.packs.firmware.signals import SIGNALS, _xorshift32

DESIGNS = [(1.0, 0.01), (0.05, 0.01), (1.0, 0.001), (0.01, 0.01), (2.0, 0.003)]


def _worst_ratio(x, design, k_q15, y0=0):
    xf, y0f = to_float(x), y0 * LSB
    ideal = reference.ideal(xf, design, y0f)
    bound = bounds.output_bound(xf, ideal, design.k_q15, y0f)
    out = model_q15(x, k_q15, y0)
    return max(abs(o * LSB - y) / b for o, y, b in zip(out, ideal, bound, strict=True))


@pytest.mark.parametrize(("tau", "dt"), DESIGNS)
def test_model_inside_bound_on_every_signal(tau, dt):
    design = Design(tau, dt)
    for make in SIGNALS.values():
        assert _worst_ratio(make(design).x, design, design.k_q15) <= 1.0


@pytest.mark.parametrize(("tau", "dt"), DESIGNS)
def test_model_inside_bound_on_random_inputs_and_start_values(tau, dt):
    design = Design(tau, dt)
    for seed in range(1, 6):
        raw = _xorshift32(seed, 1500)
        x = [(v >> 16) - 32768 for v in raw]
        y0 = (raw[0] >> 16) - 32768
        assert _worst_ratio(x, design, design.k_q15, y0) <= 1.0


def test_coefficient_two_codes_off_breaks_the_bound():
    design = Design(1.0, 0.01)
    step = [Q15_MAX] * 1000
    assert _worst_ratio(step, design, design.k_q15 + 2) > 1.0  # 328 = Euler dt/tau
    assert _worst_ratio(step, design, design.k_q15 - 2) > 1.0


def test_derivation_lists_the_pieces():
    d = bounds.derivation(326)
    assert d["coefficient_half_lsb"] == 2.0**-16
    assert d["state_half_lsb"] == 2.0**-32
    assert d["output_half_lsb"] == 2.0**-16
    assert d["double_slack"] < 1e-12
