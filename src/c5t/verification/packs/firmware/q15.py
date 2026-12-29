"""Q15 format, coefficient design and the bit-exact Python model of the C filter.

The model repeats the C arithmetic step by step with Python integers (which never
overflow), so the C output must equal it exactly, to the last bit.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

FRAC_BITS = 15
Q15_SCALE = 1 << FRAC_BITS  # 32768
Q15_MIN = -(1 << 15)
Q15_MAX = (1 << 15) - 1
STATE_SHIFT = 16  # Q15 code -> Q31 code
LSB = 1.0 / Q15_SCALE  # one output LSB, 2^-15


@dataclass(frozen=True)
class Design:
    """Filter design from the RC time constant and the sample period."""

    tau: float
    dt: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.tau) and math.isfinite(self.dt)):
            raise ValueError("tau and dt must be finite")
        if self.tau <= 0 or self.dt <= 0:
            raise ValueError("tau and dt must be positive")

    @property
    def a(self) -> float:
        """Pole of the exact (zero-order hold) discretisation, e^(-dt/tau)."""
        return math.exp(-self.dt / self.tau)

    @property
    def k(self) -> float:
        """1 - a, computed with expm1 so it keeps its digits when dt << tau."""
        return -math.expm1(-self.dt / self.tau)

    @property
    def k_q15(self) -> int:
        """Coefficient code: round(k * 2^15), which must fit 1..32767."""
        code = round(self.k * Q15_SCALE)
        if code < 1:
            raise ValueError(f"k = {self.k:.3g} rounds to 0 in Q15: dt/tau too small")
        return min(code, Q15_MAX)


def check_q15(values: Sequence[int], what: str) -> list[int]:
    """Refuse anything that is not an int16 code."""
    out = []
    for i, v in enumerate(values):
        if isinstance(v, bool) or not isinstance(v, int) or not Q15_MIN <= v <= Q15_MAX:
            raise ValueError(f"{what}[{i}] = {v!r} is not a Q15 code (int16)")
        out.append(v)
    return out


def to_float(codes: Sequence[int]) -> list[float]:
    return [c / Q15_SCALE for c in codes]


def from_float(values: Sequence[float]) -> list[int]:
    """Round to the nearest Q15 code (half up) and saturate to int16."""
    return [max(Q15_MIN, min(Q15_MAX, math.floor(v * Q15_SCALE + 0.5))) for v in values]


def _sat16(v: int) -> int:
    return max(Q15_MIN, min(Q15_MAX, v))


def model_q15(x: Sequence[int], k_q15: int, y0: int = 0) -> list[int]:
    """Bit-exact model of rc_lpf_q15_step: Q15 in and out, Q31 state, half-up rounding."""
    s = y0 << STATE_SHIFT
    out = []
    for xn in x:
        d = (xn << STATE_SHIFT) - s
        s += (k_q15 * d + (1 << 14)) >> 15
        out.append(_sat16((s + (1 << 15)) >> 16))
    return out
