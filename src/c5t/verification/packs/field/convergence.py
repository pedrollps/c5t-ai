"""Turns the errors of a mesh refinement study into observed orders and a convergence verdict.

Pure arithmetic, no FEM library: order between two meshes = log(e_coarse / e_fine) /
log(h_coarse / h_fine), with h = 1 / level. An error that stops shrinking (order near zero) means
the model converges to something other than the closed form.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Study:
    levels: tuple[int, ...]
    errors: tuple[float, ...]
    orders: tuple[float | None, ...]  # one per pair of neighbouring levels

    @property
    def finest_error(self) -> float:
        return self.errors[-1]

    @property
    def last_order(self) -> float | None:
        return self.orders[-1] if self.orders else None

    def rows(self) -> list[dict[str, float | int | None]]:
        """The table that goes into the receipt."""
        out: list[dict[str, float | int | None]] = []
        for i, (level, error) in enumerate(zip(self.levels, self.errors, strict=True)):
            out.append(
                {"level": level, "rel_l2": error, "order": self.orders[i - 1] if i else None}
            )
        return out


def order(e_coarse: float, e_fine: float, n_coarse: int, n_fine: int) -> float | None:
    """Observed order; None when an error is zero (exact on both meshes or no data)."""
    if e_coarse <= 0 or e_fine <= 0:
        return None
    return math.log(e_coarse / e_fine) / math.log(n_fine / n_coarse)


def study(levels: tuple[int, ...], errors: tuple[float, ...]) -> Study:
    if len(levels) != len(errors) or not levels:
        raise ValueError("one error per level, at least one level")
    orders = tuple(
        order(errors[i], errors[i + 1], levels[i], levels[i + 1]) for i in range(len(levels) - 1)
    )
    return Study(levels=levels, errors=errors, orders=orders)


def converges(found: Study, min_order: float, exact_below: float = 1e-13) -> bool:
    """True when the last observed order reaches min_order (or the answer is already exact)."""
    if found.finest_error <= exact_below:
        return True
    last = found.last_order
    return last is not None and last >= min_order
