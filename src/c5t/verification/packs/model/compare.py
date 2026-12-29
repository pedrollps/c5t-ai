"""Error between a run and a reference, or between two runs."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np


@dataclass(frozen=True)
class Tolerance:
    """Allowed error = abs_tol + rel_tol * peak magnitude of the reference."""

    abs_tol: float = 0.0
    rel_tol: float = 0.0

    def __post_init__(self) -> None:
        if any(isinstance(v, bool) or not np.isfinite(v) for v in (self.abs_tol, self.rel_tol)):
            raise ValueError("tolerances must be finite numbers")
        if self.abs_tol < 0 or self.rel_tol < 0 or (self.abs_tol == 0 and self.rel_tol == 0):
            raise ValueError("give abs_tol and/or rel_tol, both non-negative, not both zero")


@dataclass(frozen=True)
class Comparison:
    max_abs_error: float
    at_time: float
    peak_reference: float
    allowed: float
    within: bool

    def to_dict(self) -> dict[str, float | bool | None]:
        """Plain dict for JSON; a non-finite number becomes None."""
        out: dict[str, float | bool | None] = {}
        for key, value in asdict(self).items():
            finite = isinstance(value, bool) or np.isfinite(value)
            out[key] = value if finite else None
        return out


def compare_series(
    time: np.ndarray, got: np.ndarray, expected: np.ndarray, tol: Tolerance
) -> Comparison:
    got = np.asarray(got, dtype=float)
    expected = np.asarray(expected, dtype=float)
    if got.shape != expected.shape:
        raise ValueError(f"shape mismatch {got.shape} vs {expected.shape}")
    if not (np.all(np.isfinite(got)) and np.all(np.isfinite(expected))):
        return Comparison(float("inf"), float("nan"), float("nan"), 0.0, False)
    error = np.abs(got - expected)
    worst = int(np.argmax(error))
    peak = float(np.max(np.abs(expected)))
    allowed = tol.abs_tol + tol.rel_tol * peak
    return Comparison(
        max_abs_error=float(error[worst]),
        at_time=float(time[worst]),
        peak_reference=peak,
        allowed=allowed,
        within=bool(error[worst] <= allowed),
    )
