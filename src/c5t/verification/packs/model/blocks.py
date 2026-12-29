"""Plan chronological validation blocks and audit half-open fit and score intervals."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise


def _index(value: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class Fold:
    fit_start: int
    fit_stop: int
    validation_start: int
    validation_stop: int
    n_init: int

    @property
    def score_start(self) -> int:
        return self.validation_start + self.n_init

    def audit(self, samples: int) -> None:
        fields = (self.fit_start, self.fit_stop, self.validation_start, self.validation_stop)
        if any(not _index(v) for v in (*fields, self.n_init, samples)):
            raise ValueError("sample offsets must be integers")
        if not 0 <= self.fit_start < self.fit_stop <= samples:
            raise ValueError("fit range outside record or empty")
        if not 0 <= self.validation_start < self.validation_stop <= samples:
            raise ValueError("validation range outside record or empty")
        if self.n_init < 2 or self.score_start >= self.validation_stop:
            raise ValueError("reserve two initialization samples and at least one scored sample")
        common = min(self.fit_stop, self.validation_stop) - max(self.fit_start, self.score_start)
        if common > 0:
            raise ValueError(f"fit overlaps {common} scored samples")
        if self.fit_stop > self.validation_start:
            raise ValueError("fit must precede the entire initialization and validation interval")


def plan(samples: int, n_init: int) -> tuple[Fold, ...]:
    """Reserve the first half for the initial fit, then expand after each of three blocks."""
    if not _index(samples) or samples < 4:
        raise ValueError("need a training record of at least four samples")
    cuts = [samples // 2 + i * (samples - samples // 2) // 3 for i in range(4)]
    folds = tuple(Fold(0, start, start, stop, n_init) for start, stop in pairwise(cuts))
    for fold in folds:
        fold.audit(samples)
    return folds
