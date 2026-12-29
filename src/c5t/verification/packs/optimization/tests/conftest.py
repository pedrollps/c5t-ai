"""Shared fixtures: mutant search problems and the FX-MSD model."""

from __future__ import annotations

from dataclasses import replace

import pytest

from c5t.verification.packs.optimization.problems import MSD, ZETA_FOR_OVERSHOOT
from c5t.verification.packs.optimization.solver import SolverSettings
from c5t.verification.packs.optimization.systems import second_order_step


def _shifted_damping(factor: float):
    """Mutant objective: the damping term is scaled by ``factor`` (wrong model)."""

    def residual(x, p, s: SolverSettings) -> float:
        return second_order_step(factor * float(x[0]), p["w_n"], s).overshoot - p["overshoot"]

    def objective(x, p, s: SolverSettings) -> float:
        return residual(x, p, s) ** 2

    return objective, residual


@pytest.fixture
def mutant_problems():
    objective, residual = _shifted_damping(1.5)
    wrong = replace(ZETA_FOR_OVERSHOOT, objective=objective, residual=residual)
    no_exact = replace(ZETA_FOR_OVERSHOOT, exact=None)

    def unstable_residual(x, p, s: SolverSettings) -> float:
        target = 0.69 if s.rtol >= 1e-10 else 0.70
        return float(x[0]) - target

    unstable = replace(
        ZETA_FOR_OVERSHOOT,
        objective=lambda x, p, s: unstable_residual(x, p, s) ** 2,
        residual=unstable_residual,
        exact=lambda p: [0.69],
    )
    return {"zeta_for_overshoot": wrong, "no_exact": no_exact, "unstable": unstable}


@pytest.fixture
def msd():
    return MSD
