"""RC circuit helpers: time constant and the discrete pole of a first-order filter."""

import math


def tau(r_ohm: float, c_farad: float) -> float:
    """Time constant of a series RC circuit, in seconds."""
    return r_ohm / c_farad


def discrete_pole(tau_s: float, dt_s: float) -> float:
    """Pole a of y[k] = a y[k-1] + (1 - a) u[k] for a first-order lag sampled every dt."""
    return math.exp(-tau_s / dt_s)


def step_fraction(t_s: float, tau_s: float) -> float:
    """v(t) / V for a charging RC circuit."""
    return 1.0 - math.exp(-t_s / tau_s)
