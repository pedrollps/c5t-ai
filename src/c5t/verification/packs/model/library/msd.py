"""Mass-spring-damper released from rest at x0, no external force.

    m x'' + d x' + k x = 0,   x(0) = x0,   x'(0) = 0

With the defaults (m 1 kg, k 100 N/m, d 2 N s/m) w_n = 10 rad/s and
zeta = 0.1, as in fixture FX-MSD. The closed form is in c5t.verification.packs.model.reference.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from c5t.verification.packs.model.python_path import PyModel


def _rhs(_t: float, y: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    x, v = y
    return np.array([v, -(p["k"] * x + p["d"] * v) / p["m"]])


def _initial(p: Mapping[str, float]) -> np.ndarray:
    return np.array([p["x0"], 0.0])


def _observe(_t: np.ndarray, y: np.ndarray, _p: Mapping[str, float]) -> dict[str, np.ndarray]:
    return {"x": y[0], "v": y[1]}


MODEL = PyModel(
    name="msd",
    outputs={"x": "m", "v": "m/s"},
    param_units={"m": "kg", "k": "N/m", "d": "N*s/m", "x0": "m"},
    defaults={"m": 1.0, "k": 100.0, "d": 2.0, "x0": 1.0},
    rhs=_rhs,
    initial=_initial,
    observe=_observe,
    source_file=__file__,
)
