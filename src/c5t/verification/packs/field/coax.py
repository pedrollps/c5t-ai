"""The electrostatic case: the cross-section of a coaxial line with fixed conductor voltages.

-eps div grad V = 0 between r1 and r2. Closed form: V(r) = V1 + (V2 - V1) ln(r/r1) / ln(r2/r1).
Charge per unit length on the inner conductor: Q = C' (V1 - V2), C' = 2 pi eps / ln(r2/r1);
the outer conductor holds -Q.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .result import InputError

FIELDS = ("r_inner", "r_outer", "eps", "v_inner", "v_outer")


@dataclass(frozen=True)
class Coax:
    r_inner: float  # m
    r_outer: float  # m
    eps: float  # F/m
    v_inner: float  # V
    v_outer: float  # V

    kind = "coax"
    unit = "V"

    def exact(self, x: Any, y: Any) -> Any:
        """Closed-form voltage at (x, y)."""
        import numpy as np

        ratio = np.log(np.hypot(x, y) / self.r_inner) / math.log(self.r_outer / self.r_inner)
        return self.v_inner + (self.v_outer - self.v_inner) * ratio

    def values(self) -> dict[str, float]:
        """The fixed voltage on each conductor."""
        return {"inner": self.v_inner, "outer": self.v_outer}

    def material(self) -> dict[str, float]:
        """Coefficient c and source s of -div(c grad u) = s (no free charge here)."""
        return {"c": self.eps, "s": 0.0}

    def capacitance(self) -> float:
        """C' in F/m."""
        return 2 * math.pi * self.eps / math.log(self.r_outer / self.r_inner)

    def reactions(self) -> dict[str, float]:
        """Expected sum of (K u - f) on each conductor's nodes: the charge it holds."""
        charge = self.capacitance() * (self.v_inner - self.v_outer)
        return {"inner": charge, "outer": -charge}

    def balance_scale(self) -> float:
        """Size used to turn a charge error into a fraction."""
        return abs(self.capacitance() * (self.v_inner - self.v_outer)) or self.capacitance()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Coax:
        try:
            coax = cls(**{name: float(data[name]) for name in FIELDS})
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError(f"coax needs numbers {FIELDS}: {exc}") from exc
        if not 0 < coax.r_inner < coax.r_outer or coax.eps <= 0:
            raise InputError("coax needs 0 < r_inner < r_outer and eps > 0")
        return coax
