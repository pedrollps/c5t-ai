"""Solver settings recorded in every receipt."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

import numpy as np


@dataclass(frozen=True)
class SolverSettings:
    """Time span, output grid and tolerances for one run."""

    t_end: float
    n_points: int = 1001
    method: str = ""
    rtol: float = 1e-8
    atol: float = 1e-10
    max_step: float = 0.0

    def __post_init__(self) -> None:
        values = (self.t_end, self.rtol, self.atol, self.max_step)
        if any(isinstance(v, bool) or not np.isfinite(v) for v in values) or self.max_step < 0:
            raise ValueError("solver settings must be finite and max_step nonnegative")
        if not self.t_end > 0:
            raise ValueError("t_end must be positive")
        if type(self.n_points) is not int or self.n_points < 2:
            raise ValueError("n_points must be at least 2")
        if not (self.rtol > 0 and self.atol > 0):
            raise ValueError("rtol and atol must be positive")

    @property
    def grid(self) -> np.ndarray:
        return np.linspace(0.0, self.t_end, self.n_points)

    @property
    def output_step(self) -> float:
        return self.t_end / (self.n_points - 1)

    def tightened(self, factor: float = 10.0) -> SolverSettings:
        """Same run with tolerances divided by ``factor`` and, if set, half the max step."""
        step = self.max_step / 2.0 if self.max_step > 0 else 0.0
        return replace(self, rtol=self.rtol / factor, atol=self.atol / factor, max_step=step)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SolverSettings:
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)
