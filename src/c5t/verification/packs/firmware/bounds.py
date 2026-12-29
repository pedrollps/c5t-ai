"""Error bound for the fixed-point filter, derived from the Q15/Q31 format.

Let y be the ideal filter (exact k) and s' the fixed-point state as a real number.
With kq = K / 2^15 the coefficient the C uses:

    s'[n] = s'[n-1] + kq*(x[n] - s'[n-1]) + r[n]
    y[n]  = y[n-1]  + k *(x[n] - y[n-1])

so e = s' - y obeys  e[n] = (1 - kq)*e[n-1] + (kq - k)*(x[n] - y[n-1]) + r[n],
with e[-1] = 0 (both start at the same Q15 value). Every term is bounded by the
format alone:

- |kq - k| <= 2^-16: K = round(k * 2^15), half a Q15 LSB;
- |r[n]| <= 2^-32: the update rounds half up to a Q31 LSB, half of 2^-31;
- 0 <= 1 - kq < 1, so the recursion below never grows faster than e itself.

    E[n] = (1 - kq)*E[n-1] + 2^-16*|x[n] - y[n-1]| + 2^-32  >=  |e[n]|

The output adds one more rounding, Q31 to Q15 half up: 2^-16 (saturation only
moves it towards y, which stays inside the Q15 range). The ideal y is computed in
double precision; its own error is below 8u/kq (u = 2^-53: about 3u of rounding
per step, carried with gain 1/kq), which is added as slack.

    |y_out[n] - y[n]| <= E[n] + 2^-16 + 8u/kq
"""

from __future__ import annotations

from collections.abc import Sequence

from c5t.verification.packs.firmware.q15 import Q15_SCALE

COEF_HALF_LSB = 2.0**-16
STATE_HALF_LSB = 2.0**-32
OUTPUT_HALF_LSB = 2.0**-16
UNIT_ROUNDOFF = 2.0**-53


def double_slack(k_q15: int) -> float:
    return 8.0 * UNIT_ROUNDOFF * Q15_SCALE / k_q15


def output_bound(
    x: Sequence[float], y_ideal: Sequence[float], k_q15: int, y0: float = 0.0
) -> list[float]:
    """Per-sample bound on |fixed-point output - ideal output|, in real units."""
    kq = k_q15 / Q15_SCALE
    fixed = OUTPUT_HALF_LSB + double_slack(k_q15)
    e = 0.0
    prev = y0
    out = []
    for xn, yn in zip(x, y_ideal, strict=True):
        e = (1.0 - kq) * e + COEF_HALF_LSB * abs(xn - prev) + STATE_HALF_LSB
        out.append(e + fixed)
        prev = yn
    return out


def derivation(k_q15: int) -> dict[str, object]:
    """The pieces of the bound, for the evidence."""
    return {
        "formula": "E[n] = (1-kq)E[n-1] + 2^-16|x[n]-y[n-1]| + 2^-32; bound = E + 2^-16 + 8u/kq",
        "coefficient_half_lsb": COEF_HALF_LSB,
        "state_half_lsb": STATE_HALF_LSB,
        "output_half_lsb": OUTPUT_HALF_LSB,
        "double_slack": double_slack(k_q15),
        "steady_state_from_state_rounding": STATE_HALF_LSB * Q15_SCALE / k_q15,
    }
