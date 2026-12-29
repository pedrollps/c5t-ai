"""The heat case: a slab with fixed end temperatures, insulated sides and uniform heat made.

-k T'' = q on 0 <= x <= L (top and bottom are insulated, so the answer doesn't depend on y).
Closed form: T(x) = T0 + (T1 - T0) x / L + q x (L - x) / (2 k). The heat leaving each end per
unit depth is k H |T'| there; both ends together give out q L H, the heat made.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .result import InputError

FIELDS = ("length", "height", "k", "q", "t_left", "t_right")


@dataclass(frozen=True)
class Slab:
    length: float  # m
    height: float  # m
    k: float  # W/(m K)
    q: float  # W/m^3
    t_left: float  # K, at x = 0
    t_right: float  # K, at x = length

    kind = "slab"
    unit = "K"

    def exact(self, x: Any, y: Any) -> Any:
        """Closed-form temperature at (x, y); y is unused (insulated sides)."""
        del y
        lin = self.t_left + (self.t_right - self.t_left) * x / self.length
        return lin + self.q * x * (self.length - x) / (2 * self.k)

    def values(self) -> dict[str, float]:
        """The fixed temperature on each named boundary."""
        return {"left": self.t_left, "right": self.t_right}

    def material(self) -> dict[str, float]:
        """Coefficient c and source s of -div(c grad u) = s."""
        return {"c": self.k, "s": self.q}

    def reactions(self) -> dict[str, float]:
        """Expected sum of (K u - f) on each boundary's nodes: minus the heat leaving there."""
        slope_left = (self.t_right - self.t_left) / self.length + self.q * self.length / (
            2 * self.k
        )
        slope_right = slope_left - self.q * self.length / self.k
        return {
            "left": -self.k * self.height * slope_left,
            "right": self.k * self.height * slope_right,
        }

    def balance_scale(self) -> float:
        """Size used to turn a reaction error into a fraction."""
        span = abs(self.t_right - self.t_left)
        return abs(self.q) * self.length * self.height + self.k * self.height * span / self.length

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Slab:
        try:
            slab = cls(**{name: float(data[name]) for name in FIELDS})
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError(f"slab needs numbers {FIELDS}: {exc}") from exc
        if min(slab.length, slab.height, slab.k) <= 0:
            raise InputError("length, height and k must be positive")
        return slab
