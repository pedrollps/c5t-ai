"""Search problems for ``optimization.cma`` and outputs for ``optimization.morris``.

Each entry has a simulated route (used by the optimizer or by Morris) and an
exact route (closed form) that the check compares it with.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from c5t.verification.packs.optimization import exact
from c5t.verification.packs.optimization.solver import SolverSettings
from c5t.verification.packs.optimization.systems import msd_release, second_order_step

Params = Mapping[str, float]


@dataclass(frozen=True)
class Problem:
    """A minimisation over ``variables`` with a known exact minimiser."""

    name: str
    variables: tuple[str, ...]
    units: tuple[str, ...]
    defaults: dict[str, float]
    param_units: dict[str, str]
    x0: tuple[float, ...]
    sigma0: float
    lower: tuple[float, ...]
    upper: tuple[float, ...]
    objective: Callable[[list[float], Params, SolverSettings], float]
    exact: Callable[[Params], list[float]] | None
    residual: Callable[[list[float], Params, SolverSettings], float]


def _zeta_residual(x: list[float], p: Params, s: SolverSettings) -> float:
    return second_order_step(float(x[0]), p["w_n"], s).overshoot - p["overshoot"]


def _zeta_objective(x: list[float], p: Params, s: SolverSettings) -> float:
    return _zeta_residual(x, p, s) ** 2


ZETA_FOR_OVERSHOOT = Problem(
    name="zeta_for_overshoot",
    variables=("zeta",),
    units=("1",),
    defaults={"overshoot": 0.05, "w_n": 10.0},
    param_units={"overshoot": "1", "w_n": "rad/s"},
    x0=(0.5,),
    sigma0=0.2,
    lower=(0.01,),
    upper=(0.99,),
    objective=_zeta_objective,
    exact=lambda p: [exact.zeta_for_overshoot(p["overshoot"])],
    residual=_zeta_residual,
)

PROBLEMS: dict[str, Problem] = {ZETA_FOR_OVERSHOOT.name: ZETA_FOR_OVERSHOOT}


@dataclass(frozen=True)
class Output:
    """A simulated scalar output with its analytic gradient."""

    name: str
    unit: str
    simulate: Callable[[Params, SolverSettings], float]
    gradient: Callable[[Params], dict[str, float]]


@dataclass(frozen=True)
class SensitivityModel:
    name: str
    defaults: dict[str, float]
    param_units: dict[str, str]
    outputs: dict[str, Output] = field(default_factory=dict)


def _msd_peak(p: Params, s: SolverSettings):
    return msd_release(p["m"], p["k"], p["d"], p["x0"], s)


MSD = SensitivityModel(
    name="msd",
    defaults={"m": 1.0, "k": 100.0, "d": 2.0, "x0": 1.0},
    param_units={"m": "kg", "k": "N/m", "d": "N*s/m", "x0": "m"},
    outputs={
        "overshoot": Output(
            "overshoot", "1", lambda p, s: _msd_peak(p, s).overshoot, exact.msd_overshoot_grad
        ),
        "t_peak": Output("t_peak", "s", lambda p, s: _msd_peak(p, s).t_peak, exact.msd_t_peak_grad),
    },
)

MODELS: dict[str, SensitivityModel] = {MSD.name: MSD}
