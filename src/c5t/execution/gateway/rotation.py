"""Model rotation: a worker model that fails is skipped for a while and the next one is tried.

Only run failures count (crash, non-zero exit, timeout, no answer). A wrong answer is the judge's
and the 3-try brake's business, not a reason to rotate. Every switch is kept in `log` and goes
into the turn's receipt.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RotationConfig:
    enabled: bool = False
    cooldown_s: float = 600.0
    order: tuple[str, ...] = ()  # models to try, in order; empty = every model in [[models]]


@dataclass(frozen=True)
class Switch:
    failed: str
    next: str
    reason: str
    at: float

    def record(self) -> dict[str, object]:
        return {"failed": self.failed, "next": self.next, "reason": self.reason, "at": self.at}


class Rotation:
    def __init__(
        self, config: RotationConfig, models: Sequence[str], clock: Callable[[], float] = time.time
    ) -> None:
        self.config = config
        self.order = tuple(config.order) or tuple(models)
        self.clock = clock
        self._down: dict[str, float] = {}  # model -> time it may be tried again
        self._lock = threading.Lock()
        self.log: list[Switch] = []

    def healthy(self, model: str) -> bool:
        with self._lock:
            return self._down.get(model, 0.0) <= self.clock()

    def candidates(self, first: str) -> list[str]:
        """`first`, then the healthy models after it in the rotation order (wrapping around)."""
        if not self.config.enabled:
            return [first]
        ring = list(self.order)
        start = ring.index(first) + 1 if first in ring else 0
        rest = ring[start:] + ring[:start]
        return [first, *[m for m in rest if m != first and self.healthy(m)]]

    def failed(self, model: str, next_model: str, reason: str) -> Switch:
        now = self.clock()
        with self._lock:
            self._down[model] = now + self.config.cooldown_s
        switch = Switch(model, next_model, reason, now)
        self.log.append(switch)
        return switch
