"""Series RC circuit: time constant, capacitor charging and the matching discrete low-pass."""

import math

R = 10e3  # ohm
C = 100e-6  # F
DT = 0.01  # s, sample period of the discrete filter


def tau(r: float, c: float) -> float:
    """Time constant tau = R*C, in s for R in ohm and C in F."""
    return r * c


def v_charge(t: float, r: float, c: float, v_source: float) -> float:
    """Capacitor voltage charging from 0 V: v(t) = Vs*(1 - exp(-t/tau))."""
    return v_source * (1 - math.exp(-t / tau(r, c)))


def pole(dt: float, tau_s: float) -> float:
    """Pole of the step-invariant discrete low-pass: a = exp(-dt/tau)."""
    return math.exp(-tau_s / dt)


def lowpass(samples: list[float], dt: float, tau_s: float, y: float = 0.0) -> list[float]:
    """y[n] = a*y[n-1] + (1 - a)*x[n], starting from y; returns the output samples."""
    a = pole(dt, tau_s)
    out: list[float] = []
    for x in samples:
        y = a * y + (1 - a) * x
        out.append(y)
    return out
