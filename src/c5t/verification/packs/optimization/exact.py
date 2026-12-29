"""Closed-form answers the numerical routes are checked against.

Second order (standard form):
    overshoot(zeta)        Mp = exp(-pi zeta / sqrt(1 - zeta^2)),  0 <= zeta < 1
    zeta_for_overshoot(Mp) zeta = -ln Mp / sqrt(pi^2 + ln^2 Mp)    (5 % -> 0.6901)

Mass-spring-damper, zeta = d / (2 sqrt(k m)), w_d^2 = k/m - d^2/(4 m^2):
    overshoot = Mp(zeta),  t_peak = pi / w_d
Partial derivatives (by hand, chain rule; tests confirm them by finite differences):
    dMp/dzeta = -pi Mp (1 - zeta^2)^(-3/2)
    dzeta/dd = zeta/d,  dzeta/dk = -zeta/(2k),  dzeta/dm = -zeta/(2m),  dzeta/dx0 = 0
    dt_peak/dq = -(pi/2) W^(-3/2) dW/dq  with W = w_d^2 and
    dW/dk = 1/m,  dW/dd = -d/(2 m^2),  dW/dm = -k/m^2 + d^2/(2 m^3),  dW/dx0 = 0
"""

from __future__ import annotations

import math
from collections.abc import Mapping


def overshoot(zeta: float) -> float:
    if not 0.0 <= zeta < 1.0:
        raise ValueError("overshoot formula needs 0 <= zeta < 1")
    return math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta * zeta))


def zeta_for_overshoot(mp: float) -> float:
    if not 0.0 < mp < 1.0:
        raise ValueError("overshoot must be between 0 and 1 (a fraction, not percent)")
    ln = math.log(mp)
    return -ln / math.sqrt(math.pi * math.pi + ln * ln)


def msd_zeta(p: Mapping[str, float]) -> float:
    return p["d"] / (2.0 * math.sqrt(p["k"] * p["m"]))


def msd_overshoot(p: Mapping[str, float]) -> float:
    return overshoot(msd_zeta(p))


def _wd_squared(p: Mapping[str, float]) -> float:
    w = p["k"] / p["m"] - p["d"] ** 2 / (4.0 * p["m"] ** 2)
    if w <= 0:
        raise ValueError("not underdamped: no peak time")
    return w


def msd_t_peak(p: Mapping[str, float]) -> float:
    return math.pi / math.sqrt(_wd_squared(p))


def msd_overshoot_grad(p: Mapping[str, float]) -> dict[str, float]:
    zeta = msd_zeta(p)
    dmp = -math.pi * overshoot(zeta) * (1.0 - zeta * zeta) ** -1.5
    return {
        "m": dmp * (-zeta / (2.0 * p["m"])),
        "k": dmp * (-zeta / (2.0 * p["k"])),
        "d": dmp * (zeta / p["d"]) if p["d"] != 0 else dmp / (2.0 * math.sqrt(p["k"] * p["m"])),
        "x0": 0.0,
    }


def msd_t_peak_grad(p: Mapping[str, float]) -> dict[str, float]:
    m, k, d = p["m"], p["k"], p["d"]
    scale = -0.5 * math.pi * _wd_squared(p) ** -1.5
    return {
        "m": scale * (-k / m**2 + d * d / (2.0 * m**3)),
        "k": scale * (1.0 / m),
        "d": scale * (-d / (2.0 * m**2)),
        "x0": 0.0,
    }
