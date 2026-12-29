"""Integrator settings for the simulated objectives and outputs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_RTOL = 1e-10
DEFAULT_ATOL = 1e-12
METHOD = "DOP853"


@dataclass(frozen=True)
class SolverSettings:
    rtol: float = DEFAULT_RTOL
    atol: float = DEFAULT_ATOL

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> SolverSettings:
        data = dict(data or {})
        unknown = set(data) - {"rtol", "atol"}
        if unknown:
            raise ValueError(f"unknown solver settings: {sorted(unknown)}")
        rtol = float(data.get("rtol", DEFAULT_RTOL))
        atol = float(data.get("atol", DEFAULT_ATOL))
        if rtol <= 0 or atol <= 0:
            raise ValueError("solver rtol and atol must be positive")
        return cls(rtol=rtol, atol=atol)

    def tightened(self) -> SolverSettings:
        """Both tolerances divided by 10, for the stability re-run."""
        return SolverSettings(rtol=self.rtol / 10, atol=self.atol / 10)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"method": METHOD}
