"""Closed-form answers for the standard second-order system, used to check the simulation."""

from __future__ import annotations

import math
from itertools import pairwise


def overshoot_pct(zeta: float) -> float:
    """Percent overshoot of wn^2 / (s^2 + 2 zeta wn s + wn^2) for a unit step."""
    if zeta >= 1.0:
        return 0.0
    return 100.0 * math.exp(-zeta * math.pi / math.sqrt(1.0 - zeta * zeta))


def zeta_for_overshoot(pct: float) -> float:
    """The damping ratio that gives exactly `pct` percent overshoot (0 < pct < 100)."""
    ln = math.log(pct / 100.0)
    return -ln / math.sqrt(math.pi**2 + ln**2)


def unity_feedback_final(gain: float, dc_gain: float) -> float:
    """Final value of K*G / (1 + K*G) for a unit step, from the plant's DC gain."""
    return gain * dc_gain / (1.0 + gain * dc_gain)


def poles_2nd(m: float, b: float, k: float) -> tuple[complex, complex]:
    """Roots of m s^2 + b s + k (mass-spring-damper; the series RLC is the same with L, R, 1/C)."""
    disc = complex(b * b - 4.0 * m * k) ** 0.5
    return (-b + disc) / (2.0 * m), (-b - disc) / (2.0 * m)


def bandwidth(zeta: float, wn: float) -> float:
    """-3 dB bandwidth of the standard second-order system (Ogata's closed form)."""
    inner = 1.0 - 2.0 * zeta**2 + math.sqrt(4.0 * zeta**4 - 4.0 * zeta**2 + 2.0)
    return wn * math.sqrt(inner)


def routh(coeffs: list[float]) -> list[list[float]]:
    """The Routh array of a polynomial (highest power first); no zero-row special cases."""
    width = (len(coeffs) + 1) // 2
    rows = [
        list(coeffs[0::2]) + [0.0] * (width - len(coeffs[0::2])),
        list(coeffs[1::2]) + [0.0] * (width - len(coeffs[1::2])),
    ]
    for _ in range(len(coeffs) - 2):
        a, b = rows[-2], rows[-1]
        if b[0] == 0:
            raise ValueError("zero in the first column: the epsilon rule is not built in")
        new = [(b[0] * a[j + 1] - a[0] * b[j + 1]) / b[0] for j in range(width - 1)] + [0.0]
        rows.append(new)
    return rows


def sign_changes(column: list[float]) -> int:
    """Right-half-plane roots = sign changes in the Routh array's first column."""
    signs = [c > 0 for c in column if c != 0]
    return sum(1 for x, y in pairwise(signs) if x != y)
