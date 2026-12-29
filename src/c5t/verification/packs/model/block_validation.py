"""Refit a trusted candidate on each prefix and score its complete free-run validation trace."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from statistics import mean

import numpy as np

from c5t.verification.packs.model.blocks import Fold, plan
from c5t.verification.packs.model.operating_ranges import representative
from c5t.verification.packs.model.resample import resample


@dataclass(frozen=True)
class Drive:
    """Only the excitation, sample time and two grader-compatible initial values."""

    u: np.ndarray
    dt: float
    y0: float
    dy0: float


Predict = Callable[[Drive], tuple[np.ndarray, np.ndarray]]
Fit = Callable[[np.ndarray, np.ndarray, float, int], Predict]


def _vector(data: np.ndarray) -> np.ndarray:
    values = np.array(data, dtype=float, copy=True)
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError("expected a finite vector")
    values.flags.writeable = False
    return values


def _score(fold: Fold, u: np.ndarray, y: np.ndarray, dt: float, fit: Fit, seed: int) -> dict:
    fold.audit(len(y))
    train = slice(fold.fit_start, fold.fit_stop)
    predict = fit(_vector(u[train]), _vector(y[train]), dt, seed)
    start, stop = fold.validation_start, fold.validation_stop
    y0 = float(y[start])
    slope = (float(y[start + 1]) - y0) / dt
    if not math.isfinite(slope):
        raise ValueError("non-finite initialization slope")
    drive = Drive(_vector(u[start:stop]), dt, y0, slope)
    time, values = predict(drive)
    grid = np.arange(stop - start) * dt
    prediction = resample(time, values, grid)
    error = prediction[fold.n_init :] - y[fold.score_start : stop]
    rmse = float(np.sqrt(np.mean(error**2)))
    if not math.isfinite(rmse):
        raise ValueError("non-finite validation error")
    return {
        **asdict(fold),
        "seed": seed,
        "score_start": fold.score_start,
        "scored": len(error),
        "rmse": rmse,
    }


def validate_blocks(
    u: np.ndarray, y: np.ndarray, dt: float, n_init: int, fit: Fit, *, seed: int = 0, task=None
) -> dict:
    """Uniformly sampled SISO records. Use fresh, stateless fitters and native solver output."""
    u, y = _vector(u), _vector(y)
    _check(u, y, dt, seed)
    if task is None:
        selections = [(f, {}) for f in plan(len(y), n_init)]
    else:
        selections = representative(task, u, y, dt, n_init)
    rows = [_score(f, u, y, dt, fit, seed + i) | info for i, (f, info) in enumerate(selections)]
    return {
        "protocol": "expanding-prefix-v1" if task is None else f"range-v2.2-{task}",
        "dt": dt,
        "samples": len(y),
        "folds": rows,
        "mean_rmse": mean(row["rmse"] for row in rows),
    }


def _check(u, y, dt, seed):
    if u.shape != y.shape or not math.isfinite(dt) or dt <= 0:
        raise ValueError("input and output must share one positive sample period and length")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
