"""The magnetostatic case: a round wire carrying current inside a circular boundary held at Az = 0.

-div((1/mu) grad Az) = J inside the wire (J = I / (pi a^2)), 0 outside. Closed form:
Az = mu I/(2 pi) ln(R/r) outside the wire, and adds mu J (a^2 - r^2)/4 inside it. Ampere's law
gives the balance: the reaction on the outer boundary is minus the current enclosed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .result import InputError

FIELDS = ("r_wire", "r_outer", "current", "mu")


@dataclass(frozen=True)
class Wire:
    r_wire: float  # m, wire radius a
    r_outer: float  # m, boundary radius R (Az = 0 there)
    current: float  # A
    mu: float  # H/m, same inside and outside

    kind = "wire"
    unit = "Wb/m"

    @property
    def density(self) -> float:
        """Current density J in A/m^2."""
        return self.current / (math.pi * self.r_wire**2)

    def exact(self, x: Any, y: Any) -> Any:
        """Closed-form Az at (x, y)."""
        import numpy as np

        r = np.hypot(x, y)
        outside = (
            self.mu * self.current / (2 * math.pi) * np.log(self.r_outer / np.maximum(r, 1e-300))
        )
        at_edge = self.mu * self.current / (2 * math.pi) * math.log(self.r_outer / self.r_wire)
        inside = at_edge + self.mu * self.density * (self.r_wire**2 - r**2) / 4
        return np.where(r < self.r_wire, inside, outside)

    def values(self) -> dict[str, float]:
        """Az is held at zero on the outer boundary."""
        return {"outer": 0.0}

    def material(self) -> dict[str, float]:
        """Coefficient c = 1/mu; source s = J, applied only to the wire's elements."""
        return {"c": 1.0 / self.mu, "s": self.density}

    def reactions(self) -> dict[str, float]:
        """Expected sum of (K u - f) on the outer boundary: minus the current enclosed."""
        return {"outer": -self.current}

    def balance_scale(self) -> float:
        return abs(self.current) or 1.0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Wire:
        try:
            wire = cls(**{name: float(data[name]) for name in FIELDS})
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError(f"wire needs numbers {FIELDS}: {exc}") from exc
        if not 0 < wire.r_wire < wire.r_outer or wire.mu <= 0:
            raise InputError("wire needs 0 < r_wire < r_outer and mu > 0")
        return wire
