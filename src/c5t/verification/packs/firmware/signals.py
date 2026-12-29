"""Deterministic Q15 test signals: step, impulse, sine, noise, saturation edges.

Everything here is made from integers or from math.sin and a fixed xorshift32
generator, so the same signal comes out on every machine and Python version.
Each signal says whether the reference has a closed form for it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from c5t.verification.packs.firmware.q15 import Q15_MAX, Q15_MIN, Design, from_float


@dataclass(frozen=True)
class Signal:
    name: str
    x: list[int]
    closed_form: str | None = None  # "step" or "impulse"
    amplitude: int = 0


def step(design: Design) -> Signal:
    """Full-scale step held for 10 tau (FX-RC: y(tau)/X = 0.632 at sample tau/dt - 1)."""
    n = max(1, round(10 * design.tau / design.dt))
    return Signal("step", [Q15_MAX] * n, "step", Q15_MAX)


def impulse(design: Design) -> Signal:
    """One full-scale sample, then zeros for 6 tau."""
    n = max(2, round(6 * design.tau / design.dt))
    return Signal("impulse", [Q15_MAX] + [0] * (n - 1), "impulse", Q15_MAX)


def sine(design: Design) -> Signal:
    """0.9 full scale at the corner frequency, then at ten times it (3 periods each)."""
    fc = 1.0 / (2.0 * math.pi * design.tau)
    out: list[float] = []
    for f in (fc, 10.0 * fc):
        n = max(8, round(3.0 / (f * design.dt)))
        out += [0.9 * math.sin(2.0 * math.pi * f * i * design.dt) for i in range(n)]
    return Signal("sine", from_float(out))


def _xorshift32(seed: int, n: int) -> list[int]:
    state = seed & 0xFFFFFFFF or 1
    out = []
    for _ in range(n):
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        out.append(state)
    return out


def noise(design: Design, seed: int = 0xC5F1) -> Signal:
    """Uniform full-scale noise, 2000 samples, fixed seed."""
    del design  # same length whatever the design
    return Signal("noise", [(v >> 16) - (1 << 15) for v in _xorshift32(seed, 2000)])


def saturation(design: Design) -> Signal:
    """Hold +max, jump to -max (the largest x - s), hold, then flip every sample."""
    hold = max(1, round(10 * design.tau / design.dt))
    flips = [Q15_MAX if i % 2 else Q15_MIN for i in range(400)]
    return Signal("saturation", [Q15_MAX] * hold + [Q15_MIN] * hold + flips)


SIGNALS: dict[str, Callable[[Design], Signal]] = {
    "step": step,
    "impulse": impulse,
    "sine": sine,
    "noise": noise,
    "saturation": saturation,
}


def make(names: list[str], design: Design) -> list[Signal]:
    unknown = [n for n in names if n not in SIGNALS]
    if unknown:
        raise ValueError(f"unknown signals {unknown}; known: {sorted(SIGNALS)}")
    return [SIGNALS[n](design) for n in names]
