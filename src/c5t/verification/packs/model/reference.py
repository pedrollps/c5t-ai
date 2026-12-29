"""Closed-form answers for the library models.

These stand in for references locked in Base B. In c5t, a reference counts
only once it is locked there (closed form with a receipt, CITED source or
measured data); see the README.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np

RefFn = Callable[[np.ndarray, Mapping[str, float]], dict[str, np.ndarray]]


@dataclass(frozen=True)
class Reference:
    name: str
    model: str
    outputs: dict[str, str]
    statement: str
    fn: RefFn


def _rc_step_charge(t: np.ndarray, p: Mapping[str, float]) -> dict[str, np.ndarray]:
    tau = p["R"] * p["C"]
    return {"v_c": p["V"] * (1.0 - np.exp(-t / tau))}


def _msd_free_underdamped(t: np.ndarray, p: Mapping[str, float]) -> dict[str, np.ndarray]:
    wn = np.sqrt(p["k"] / p["m"])
    zeta = p["d"] / (2.0 * np.sqrt(p["k"] * p["m"]))
    if not 0.0 <= zeta < 1.0:
        raise ValueError(f"msd_free_underdamped needs 0 <= zeta < 1, got {zeta:.4g}")
    root = np.sqrt(1.0 - zeta**2)
    wd = wn * root
    decay = p["x0"] * np.exp(-zeta * wn * t)
    x = decay * (np.cos(wd * t) + zeta / root * np.sin(wd * t))
    v = -decay * wn / root * np.sin(wd * t)
    return {"x": x, "v": v}


def _dcm_step(t: np.ndarray, p: Mapping[str, float]) -> dict[str, np.ndarray]:
    """Linear 2-state system from rest under constant inputs: x(t) = V diag(...) V^-1 B u."""
    a = np.array([[-p["R"] / p["L"], -p["k_e"] / p["L"]], [p["k_t"] / p["J"], -p["b"] / p["J"]]])
    u = np.array([p["V"] / p["L"], -p["tau_load"] / p["J"]])
    lam, vec = np.linalg.eig(a)
    if np.any(np.abs(lam) < 1e-12):
        raise ValueError("dcm_step needs a system matrix with no zero eigenvalue")
    coeff = np.linalg.solve(vec, u)
    growth = np.expm1(np.outer(t, lam)) / lam
    x = np.real((growth * coeff) @ vec.T)
    return {"i": x[:, 0], "w": x[:, 1]}


REFERENCES: dict[str, Reference] = {
    r.name: r
    for r in (
        Reference(
            name="rc_step_charge",
            model="rc",
            outputs={"v_c": "V"},
            statement="v_c(t) = V (1 - exp(-t / (R C)))",
            fn=_rc_step_charge,
        ),
        Reference(
            name="msd_free_underdamped",
            model="msd",
            outputs={"x": "m", "v": "m/s"},
            statement=(
                "x(t) = x0 exp(-zeta wn t) (cos(wd t) + zeta / sqrt(1 - zeta^2) sin(wd t)), "
                "wn = sqrt(k / m), zeta = d / (2 sqrt(k m)), wd = wn sqrt(1 - zeta^2)"
            ),
            fn=_msd_free_underdamped,
        ),
        Reference(
            name="dcm_step",
            model="dcm",
            outputs={"i": "A", "w": "rad/s"},
            statement=(
                "x' = A x + B u from rest, A = [[-R/L, -k_e/L], [k_t/J, -b/J]], "
                "x(t) = A^-1 (e^{At} - I) B u, by eigenvalues"
            ),
            fn=_dcm_step,
        ),
    )
}
