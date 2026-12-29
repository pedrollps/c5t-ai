"""Validate native solver coverage before putting a trajectory on the requested grid."""

from __future__ import annotations

import numpy as np


def _coverage(time: np.ndarray, grid: np.ndarray) -> None:
    if time.size < 2 or time[0] >= time[-1] or np.any(time[1:] < time[:-1]):
        raise ValueError("solver time must advance without a backwards step")
    if grid.ndim != 1 or not grid.size or np.any(grid[1:] <= grid[:-1]):
        raise ValueError("expected a nonempty, strictly increasing grid")
    # Permit roundoff at the endpoints only. Never tolerate a missing grid interval.
    scale = max(abs(grid[0]), abs(grid[-1]))
    eps = 16 * np.finfo(float).eps * scale
    if grid.size > 1:
        eps = min(eps, float(np.min(np.diff(grid))) / 4)
    if time[0] - grid[0] > eps or grid[-1] - time[-1] > eps:
        raise ValueError(
            f"incomplete trajectory [{time[0]}, {time[-1]}] for [{grid[0]}, {grid[-1]}]"
        )


def resample(time: np.ndarray, values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Interpolate over covered times only. At a repeated event keep the last value."""
    time = np.asarray(time, dtype=float)
    values = np.asarray(values, dtype=float)
    grid = np.asarray(grid, dtype=float)
    if time.shape != values.shape or time.ndim != 1:
        raise ValueError("time and values must be 1-D arrays of the same length")
    if not all(np.isfinite(a).all() for a in (time, values, grid)):
        raise ValueError("non-finite simulation time, value or requested grid")
    # The fit loop often receives output already validated on exactly this grid.
    if (
        grid.ndim == 1
        and time.size >= 2
        and np.array_equal(time, grid)
        and np.all(time[1:] > time[:-1])
    ):
        return values.copy()
    _coverage(time, grid)
    keep = np.r_[time[:-1] != time[1:], True]
    result = np.interp(grid, time[keep], values[keep])
    if not np.isfinite(result).all():
        raise ValueError("non-finite interpolated trajectory")
    return result
