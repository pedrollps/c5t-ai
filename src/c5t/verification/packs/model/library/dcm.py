"""DC motor (FX-DCM): armature circuit coupled to a rotating load, plus two planted mutants.

    L di/dt = V - R i - k_e w        (electrical)
    J dw/dt = k_t i - b w - tau_load (mechanical)

Starts at rest. Outputs: current i, speed w, and the power and energy terms the energy
balance check reads (p_in = V i; losses p_r = R i^2, p_b = b w^2; load p_load = tau_load w;
stored e_store = L i^2 / 2 + J w^2 / 2). With k_t = k_e the energy balances exactly.

Defaults: a small motor, k_e = 0.0105 V/rpm = 0.100268 V*s/rad (so k_t = 0.100268 N*m/A).
Mutants (each a model of its own, so the change is inside the model, as the plan asks):
- dcm_ke_rpm: k_e typed as 0.0105, the V/rpm number, in a V*s/rad slot;
- dcm_kt_ke: k_t = 0.12 while k_e = 0.100268, so the power converted is not conserved.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from c5t.verification.packs.model.python_path import PyModel

K_SI = 0.0105 * 60.0 / (2.0 * np.pi)  # 0.0105 V/rpm in V*s/rad

UNITS = {
    "R": "ohm",
    "L": "H",
    "k_e": "V*s/rad",
    "k_t": "N*m/A",
    "J": "kg*m^2",
    "b": "N*m*s/rad",
    "V": "V",
    "tau_load": "N*m",
}
OUTPUTS = {
    "i": "A",
    "w": "rad/s",
    "p_in": "W",
    "p_r": "W",
    "p_b": "W",
    "p_load": "W",
    "e_store": "J",
}
DEFAULTS = {
    "R": 1.0,
    "L": 0.5,
    "k_e": K_SI,
    "k_t": K_SI,
    "J": 0.01,
    "b": 0.1,
    "V": 12.0,
    "tau_load": 0.0,
}


def _rhs(_t: float, y: np.ndarray, p: Mapping[str, float]) -> np.ndarray:
    i, w = y
    di = (p["V"] - p["R"] * i - p["k_e"] * w) / p["L"]
    dw = (p["k_t"] * i - p["b"] * w - p["tau_load"]) / p["J"]
    return np.array([di, dw])


def _initial(_p: Mapping[str, float]) -> np.ndarray:
    return np.array([0.0, 0.0])


def _observe(_t: np.ndarray, y: np.ndarray, p: Mapping[str, float]) -> dict[str, np.ndarray]:
    i, w = y
    return {
        "i": i,
        "w": w,
        "p_in": p["V"] * i,
        "p_r": p["R"] * i**2,
        "p_b": p["b"] * w**2,
        "p_load": p["tau_load"] * w,
        "e_store": 0.5 * p["L"] * i**2 + 0.5 * p["J"] * w**2,
    }


def _model(name: str, **changed: float) -> PyModel:
    return PyModel(
        name=name,
        outputs=dict(OUTPUTS),
        param_units=dict(UNITS),
        defaults=DEFAULTS | changed,
        rhs=_rhs,
        initial=_initial,
        observe=_observe,
        source_file=__file__,
    )


MODEL = _model("dcm")
MUTANT_KE_RPM = _model("dcm_ke_rpm", k_e=0.0105)
MUTANT_KT_KE = _model("dcm_kt_ke", k_t=0.12)
