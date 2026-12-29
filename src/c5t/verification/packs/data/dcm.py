"""Closed-form step response of a DC motor (stand-in for FX-DCM's model).

Armature voltage steps from 0 to ``V`` at ``t_step``; the motor starts at rest.

    L di/dt = V - R i - k_e w
    J dw/dt = k_t i - b w - T_load

With x = (i, w) this is x' = A x + u, so for t >= t_step
x(t) = x_ss + expm(A (t - t_step)) (x0 - x_ss), x_ss = -A^-1 u. The 2x2 matrix
exponential is written in closed form (Cayley-Hamilton), so no solver is involved.
Units: V in V, R in ohm, L in H, k_t in N*m/A, k_e in V*s/rad, J in kg*m^2,
b in N*m*s/rad, T_load in N*m; outputs i in A and omega in rad/s.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from c5t.verification.packs.data.result import InputError

PARAM_UNITS = {
    "V": "V",
    "R": "ohm",
    "L": "H",
    "k_t": "N*m/A",
    "k_e": "V*s/rad",
    "J": "kg*m^2",
    "b": "N*m*s/rad",
    "T_load": "N*m",
    "t_step": "s",
}
OUTPUT_UNITS = {"i": "A", "omega": "rad/s", "v": "V"}
OPTIONAL = {"T_load": 0.0, "t_step": 0.0}


@dataclass(frozen=True)
class MotorParams:
    V: float
    R: float
    L: float
    k_t: float
    k_e: float
    J: float
    b: float
    T_load: float = 0.0
    t_step: float = 0.0

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object]) -> MotorParams:
        unknown = sorted(set(raw) - set(PARAM_UNITS))
        if unknown:
            raise InputError(f"unknown motor parameters: {unknown}")
        values = dict(OPTIONAL)
        for key in PARAM_UNITS:
            if key in raw:
                values[key] = _finite(raw[key], key)
            elif key not in OPTIONAL:
                raise InputError(f"motor parameter {key} is missing")
        for key in ("R", "L", "J"):
            if values[key] <= 0:
                raise InputError(f"motor parameter {key} must be positive")
        return cls(**values)


def _finite(value: object, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not np.isfinite(value):
        raise InputError(f"motor parameter {key} must be a finite number")
    return float(value)


def _expm2(a: np.ndarray, t: np.ndarray) -> np.ndarray:
    """expm(a * t) for a 2x2 matrix and many t: shape (len(t), 2, 2).

    With s = tr(a)/2 and q = sqrt(s^2 - det(a)):
    expm(a t) = e^(s t) [cosh(q t) I + sinh(q t)/q (a - s I)], written with
    e^((s+q) t) and e^((s-q) t) so a stable matrix never overflows for large t.
    """
    t = np.asarray(t, dtype=float)
    s = np.trace(a) / 2.0
    q = np.sqrt(complex(s * s - np.linalg.det(a)))
    if abs(q) < 1e-12 * max(abs(s), 1.0):
        c = np.exp(s * t).astype(complex)
        k = t * c
    else:
        ep, em = np.exp((s + q) * t), np.exp((s - q) * t)
        c, k = (ep + em) / 2.0, (ep - em) / (2.0 * q)
    shifted = a - s * np.eye(2)
    out = c[:, None, None] * np.eye(2) + k[:, None, None] * shifted
    return out.real


def step_response(p: MotorParams, times: np.ndarray) -> dict[str, np.ndarray]:
    """Current, speed and voltage at ``times``."""
    times = np.asarray(times, dtype=float)
    a = np.array([[-p.R / p.L, -p.k_e / p.L], [p.k_t / p.J, -p.b / p.J]])
    u = np.array([p.V / p.L, -p.T_load / p.J])
    try:
        x_ss = -np.linalg.solve(a, u)
    except np.linalg.LinAlgError as exc:
        raise InputError("motor has no steady state (b and k_t*k_e are both zero)") from exc
    tau = np.clip(times - p.t_step, 0.0, None)
    x = x_ss - _expm2(a, tau) @ x_ss
    on = times >= p.t_step
    return {
        "i": np.where(on, x[:, 0], 0.0),
        "omega": np.where(on, x[:, 1], 0.0),
        "v": np.where(on, p.V, 0.0),
    }


def steady_state(p: MotorParams) -> tuple[float, float]:
    """(i_ss, omega_ss) from the closed form, for tests and the fixture text."""
    det = p.R * p.b + p.k_t * p.k_e
    omega = (p.k_t * p.V - p.R * p.T_load) / det
    current = (p.b * p.V + p.k_e * p.T_load) / det
    return current, omega
