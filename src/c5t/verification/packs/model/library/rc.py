"""Series RC circuit charged by a voltage step at t = 0, capacitor empty at start.

    dv_c/dt = (V - v_c) / (R C),   v_c(0) = 0

Closed form: v_c(t) = V (1 - exp(-t / (R C))). With the defaults (10 kOhm,
100 uF) the time constant is 1 s, as in fixture FX-RC.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from c5t.verification.packs.model.python_path import PyModel


def _rhs(_t: float, y: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    return np.array([(p["V"] - y[0]) / (p["R"] * p["C"])])


def _initial(_p: Mapping[str, float]) -> np.ndarray:
    return np.array([0.0])


def _observe(_t: np.ndarray, y: np.ndarray, _p: Mapping[str, float]) -> dict[str, np.ndarray]:
    return {"v_c": y[0]}


MODEL = PyModel(
    name="rc",
    outputs={"v_c": "V"},
    param_units={"R": "ohm", "C": "F", "V": "V"},
    defaults={"R": 10e3, "C": 100e-6, "V": 1.0},
    rhs=_rhs,
    initial=_initial,
    observe=_observe,
    source_file=__file__,
)
