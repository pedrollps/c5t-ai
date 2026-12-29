"""Leftover-error test: planted cases set its limits (right model quiet, missing term flagged)."""

from __future__ import annotations

import numpy as np
import pytest

from c5t.verification.packs.data import structure

N, SEEDS = 8000, 30


def _ar1(rng: np.random.Generator, n: int, rho: float, sd: float) -> np.ndarray:
    """Coloured sensor noise, sampled far faster than it changes (lag-1 correlation rho)."""
    w = rng.normal(0, sd * np.sqrt(1 - rho**2), n)
    # Keep the order of operations, avoiding numpy scalar dispatch at each step.
    x = w.tolist()
    for k in range(1, n):
        x[k] = rho * x[k - 1] + x[k]
    return np.asarray(x)


def _pulses(t: np.ndarray) -> np.ndarray:
    phase = t % 0.2
    rise = 8 * (1 - np.exp(-phase / 0.01))
    return np.where(phase < 0.1, rise, 8 * np.exp(-(phase - 0.1) / 0.01))


def _case(seed: int, kind: str) -> tuple[np.ndarray, np.ndarray, dict, np.ndarray]:
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 0.8, N)
    i = _pulses(t)
    rest, noise = _ar1(rng, 1000, 0.95, 0.02), _ar1(rng, N, 0.95, 0.02)
    if kind == "right":
        y, model = 0.5 * i + noise, 0.5 * i
    elif kind == "missing":  # a cubic term (like saturation) the model leaves out
        y = 0.5 * i - 0.004 * i**3 + noise
        model = (np.dot(i, y) / np.dot(i, i)) * i  # the best the linear model can do
    else:  # a lag the model leaves out
        lagged = [0.0] * N
        gain = float(t[1] / 0.004)
        for m, force in enumerate((0.5 * i[1:]).tolist(), 1):
            lagged[m] = lagged[m - 1] + gain * (force - lagged[m - 1])
        y, model = np.asarray(lagged) + noise, 0.5 * i
    return t, y - model, {"i": i}, rest


def _flags(kind: str) -> int:
    return sum(
        structure.assess(*_case(seed, kind)[:3], noise=_case(seed, kind)[3])["suspect"]
        for seed in range(SEEDS)
    )


def test_a_right_model_with_coloured_noise_is_not_flagged() -> None:
    assert _flags("right") <= 2  # about alpha; 1 in 100 when calibrated


@pytest.mark.parametrize("kind", ["missing", "lag"])
def test_a_model_missing_a_term_is_flagged(kind: str) -> None:
    assert _flags(kind) >= SEEDS - 2


def test_the_lag_is_seen_in_the_rate_of_change() -> None:
    found = structure.assess(*_case(0, "lag")[:3], noise=_case(0, "lag")[3])
    assert any(c["input"] == "di/dt" and c["suspect"] for c in found["follows"])


def test_white_noise_needs_no_noise_window() -> None:
    t = np.linspace(0, 1, 3000)
    i = 4 * np.sin(2 * np.pi * 3 * t)
    quiet = [
        structure.assess(t, np.random.default_rng(s).normal(0, 0.01, t.size), {"i": i})["suspect"]
        for s in range(SEEDS)
    ]
    assert sum(quiet) <= 2


def test_small_and_constant_inputs_give_no_verdict() -> None:
    e = np.zeros(8)
    assert structure.runs(e, 1)["p"] == 1.0
    assert structure.correlation(e, np.arange(8.0))["p"] == 1.0
    assert structure.corr_length(np.ones(3)) == 1
    assert structure.lag1(np.ones(5)) == 0.0
