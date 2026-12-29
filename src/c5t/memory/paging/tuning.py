"""Self-tuning heat weights: a page that faults soon after it was evicted nudges one weight up.

The idea is ARC's (Megiddo and Modha, FAST 2003): remember recently evicted addresses (a ghost
list), and when one is asked for again, the eviction was a mistake, so shift the balance
towards what would have kept it. ARC moves its recency/frequency split; here the two weights
of the heat score move instead: a page seen 2+ times raises the visits weight, a page seen
once raises the recency weight. Every change is clamped to [low, high], every turn decays both
weights back towards their starting values, and every change is logged with the fault that
caused it, so a replay of the same turns gives the same weights.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Weights:
    """The heat score's two weights (MemoryOS: heat = a*visits + c*recency, both 1 there)."""

    visits: float = 1.0
    recency: float = 1.0


@dataclass
class Tuner:
    """Moves the weights on refaults, within bounds, with decay; logs every change."""

    weights: Weights = field(default_factory=Weights)
    start: Weights = field(default_factory=Weights)
    step: float = 0.25
    low: float = 0.25
    high: float = 4.0
    decay: float = 0.98  # per turn, the share of the distance from the start that stays
    log: list[dict[str, Any]] = field(default_factory=list)

    def refault(self, vaddr: int, visits: int, turn: int) -> None:
        """The page at vaddr was evicted and is wanted again: favour what would have kept it."""
        term = "visits" if visits >= 2 else "recency"
        old = getattr(self.weights, term)
        new = min(self.high, max(self.low, old + self.step))
        if new == old:
            return
        setattr(self.weights, term, new)
        self.log.append(
            {
                "turn": turn,
                "fault": vaddr,
                "visits_then": visits,
                "weight": term,
                "old": round(old, 4),
                "new": round(new, 4),
            }
        )

    def tick(self) -> None:
        """One turn passed: both weights move part of the way back to where they started."""
        for term in ("visits", "recency"):
            now, base = getattr(self.weights, term), getattr(self.start, term)
            setattr(self.weights, term, base + (now - base) * self.decay)
