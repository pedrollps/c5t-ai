"""Simulated responses, found by integrating the ODE (never from the closed form).

Both functions stop at the first peak with a terminal event on the velocity, so
the peak value and time come from the integrator's event location, not from a
sampled grid.

- Standard second-order system (FX-2ND, "padrao"), unit step from rest:
      y'' + 2 zeta w_n y' + w_n^2 y = w_n^2,   y(0) = 0,  y'(0) = 0
  overshoot = y(t_peak) - 1, where t_peak is the first time y' falls through 0.
- Mass-spring-damper (FX-MSD) released from rest at x0 (as the model pack):
      m x'' + d x' + k x = 0,   x(0) = x0,  x'(0) = 0
  overshoot = -x(t_peak) / x0, where t_peak is the first time x' rises through 0
  (the first swing past zero). This ratio equals the step-response overshoot.

Near the end of an overdamped response the velocity hovers around zero at
round-off level, which would fire a false event. So the velocity event is armed
only once the response has gone past equilibrium by more than PEAK_FLOOR (a
fraction of the step or of x0). Smaller swings count as no overshoot, which
for the standard system means zeta above about 0.98.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from c5t.verification.packs.optimization.result import ModelRunError
from c5t.verification.packs.optimization.solver import METHOD, SolverSettings

CACHE_SIZE = 4096  # the same inputs always give the same peak, so repeats are looked up
HORIZON = 100.0  # natural time units (1 / w_n) to wait for the first peak
PEAK_FLOOR = 1e-7


@dataclass(frozen=True)
class Peak:
    overshoot: float
    t_peak: float


def _first_peak(rhs, y0, t_end: float, past, direction: float, settings: SolverSettings):
    """First velocity zero (in ``direction``) after ``past(y)`` exceeds PEAK_FLOOR."""

    def velocity(_t, y):
        # Before the response is past equilibrium, hold the sign the velocity has
        # on the way there, so no crossing can be found.
        return y[1] if past(y) > PEAK_FLOOR else -direction

    from scipy.integrate import solve_ivp  # 0.3 s at start: only when simulating

    velocity.terminal = True
    velocity.direction = direction
    sol = solve_ivp(
        rhs,
        (0.0, t_end),
        y0,
        method=METHOD,
        rtol=settings.rtol,
        atol=settings.atol,
        events=velocity,
    )
    if sol.status == -1:
        raise ModelRunError(f"integration failed: {sol.message}")
    if sol.t_events[0].size == 0:
        return None
    return float(sol.t_events[0][0]), np.asarray(sol.y_events[0][0], dtype=float)


@lru_cache(maxsize=CACHE_SIZE)
def second_order_step(zeta: float, w_n: float, settings: SolverSettings) -> Peak:
    """Overshoot and peak time of the standard second-order step response."""
    if w_n <= 0:
        raise ValueError("w_n must be positive")

    def rhs(_t, y):
        return [y[1], w_n * w_n * (1.0 - y[0]) - 2.0 * zeta * w_n * y[1]]

    found = _first_peak(rhs, [0.0, 0.0], HORIZON / w_n, lambda y: y[0] - 1.0, -1.0, settings)
    if found is None:
        return Peak(overshoot=0.0, t_peak=float("inf"))
    t_peak, state = found
    return Peak(overshoot=float(state[0] - 1.0), t_peak=t_peak)


@lru_cache(maxsize=CACHE_SIZE)
def msd_release(m: float, k: float, d: float, x0: float, settings: SolverSettings) -> Peak:
    """First swing of the mass-spring-damper released from rest at x0."""
    if m <= 0 or k <= 0 or x0 == 0:
        raise ValueError("m and k must be positive and x0 non-zero")

    def rhs(_t, y):
        return [y[1], -(k * y[0] + d * y[1]) / m]

    t_end = HORIZON * float(np.sqrt(m / k))
    sign = 1.0 if x0 > 0 else -1.0
    found = _first_peak(rhs, [x0, 0.0], t_end, lambda y: -y[0] / x0, sign, settings)
    if found is None:
        raise ModelRunError("no swing past zero: the system does not oscillate here")
    t_peak, state = found
    return Peak(overshoot=float(-state[0] / x0), t_peak=t_peak)
