"""Independent references: the ideal filter in floating point and its closed forms.

The ideal filter is the exact discretisation of the RC circuit under a zero-order
hold, y[n] = a*y[n-1] + (1 - a)*x[n] with a = e^(-dt/tau), using the exact a
(not the Q15 coefficient). For a step and an impulse it has closed forms, which
also tie it to FX-RC: after a full-scale step, y(tau)/X = 1 - e^-1 = 0.632.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from c5t.verification.packs.firmware.q15 import Design


def ideal(x: Sequence[float], design: Design, y0: float = 0.0) -> list[float]:
    """The ideal filter in double precision (difference form, as the C)."""
    k = design.k
    y = y0
    out = []
    for xn in x:
        y += k * (xn - y)
        out.append(y)
    return out


def closed_step(n: int, amplitude: float, design: Design, y0: float = 0.0) -> list[float]:
    """Step of size ``amplitude`` from y0: y[i] = X + (y0 - X) * a^(i + 1)."""
    return [
        amplitude + (y0 - amplitude) * math.exp(-(i + 1) * design.dt / design.tau) for i in range(n)
    ]


def closed_impulse(n: int, amplitude: float, design: Design) -> list[float]:
    """Single sample of size ``amplitude`` at i = 0, from rest: y[i] = k * X * a^i."""
    return [design.k * amplitude * math.exp(-i * design.dt / design.tau) for i in range(n)]
