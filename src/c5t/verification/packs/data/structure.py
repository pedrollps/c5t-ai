"""Tells whether a model's leftover error looks like noise or follows a pattern.

Two tests on the residual e(t) = measured - model, numpy only:

1. **Follows the input:** Pearson and Spearman correlation of e with each input x, x squared and
   dx/dt. Suspect when |r| reaches ``r_min`` and p is below ``alpha``.
2. **Long runs:** a Wald-Wolfowitz runs test on the signs of e, too few sign changes meaning a
   slow pattern (drift, a missing lag). Suspect when p is below ``alpha``.

Samples taken much faster than the noise changes are not independent, and with thousands of
them p is almost always tiny. So both tests use an effective sample size: the correlation
p-values use n (1 - a b) / (1 + a b) with a and b the two series' lag-1 autocorrelations
(Bartlett), and the runs test keeps one sample per noise correlation length. That length is
measured on ``noise`` (the measured signal while nothing moves) when given, else taken as one
sample, which assumes white noise. The thresholds were set on planted cases (see the tests):
a right model with oversampled, coloured noise must not be flagged; a model missing a term must.

A suspect result is a mark, never a verdict: the check that uses it keeps FAIL as FAIL and
turns a PASS into INDETERMINATE, "model structure suspect", with these numbers as evidence.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

R_MIN = 0.4
ALPHA = 0.01


def lag1(x: np.ndarray) -> float:
    """Lag-1 autocorrelation (0 for a constant series)."""
    x = x - x.mean()
    den = float(np.dot(x, x))
    return float(np.dot(x[:-1], x[1:]) / den) if den > 0 and x.size > 2 else 0.0


def corr_length(x: np.ndarray) -> int:
    """Samples until the autocorrelation first drops below 1/e (at least 1)."""
    x = x - x.mean()
    den = float(np.dot(x, x))
    if den <= 0 or x.size < 4:
        return 1
    stop = x.size // 2
    # Short-memory noise normally crosses in a handful of direct products.
    for lag in range(1, min(65, stop)):
        if float(np.dot(x[:-lag], x[lag:])) / den < math.exp(-1):
            return lag
    return _long_memory(x, den, stop)


def _long_memory(x, den, stop):
    """Screen long lags by linear autocorrelation, resolving close calls directly."""
    start = 65
    if x.size >= 2048 and x.dtype == np.float64 and np.finfo(float).tiny <= den < math.inf:
        size = 1 << (2 * x.size - 1).bit_length()
        spectrum = np.fft.rfft(x / math.sqrt(den), size)
        ac = np.fft.irfft(spectrum * spectrum.conj(), size)[start:stop]
        # Allow far more than the double precision dot-product error at this length.
        margin = max(1e-10, 16 * x.size * np.finfo(float).eps)
        possible = ~(ac > math.exp(-1) + margin)
        if not possible.any():
            return stop
        start += int(possible.argmax())
    for lag in range(start, stop):
        if float(np.dot(x[:-lag], x[lag:])) / den < math.exp(-1):
            return lag
    return x.size // 2


def _p_two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def _rank(x: np.ndarray) -> np.ndarray:
    order = np.argsort(x, kind="stable")
    ranks = np.empty(x.size)
    ranks[order] = np.arange(x.size)
    return ranks


def correlation(e: np.ndarray, x: np.ndarray, rank: bool = False) -> dict[str, float]:
    """r, effective sample size and p of e against x (Spearman when rank)."""
    a, b = (_rank(e), _rank(x)) if rank else (e, x)
    return _pair(a, b, float(np.std(a)), lag1(a))


def _pair(a, b, sa, auto):
    sb = float(np.std(b))
    if sa == 0 or sb == 0:
        return {"r": 0.0, "n_eff": float(a.size), "p": 1.0}
    r = float(np.mean((a - a.mean()) * (b - b.mean())) / (sa * sb))
    ab = auto * lag1(b)
    n_eff = max(a.size * (1 - ab) / (1 + ab), 4.0)
    z = math.atanh(max(min(r, 0.999999), -0.999999)) * math.sqrt(n_eff - 3)
    return {"r": r, "n_eff": n_eff, "p": _p_two_sided(z)}


def runs(e: np.ndarray, step: int) -> dict[str, float]:
    """Runs test on the signs of every step-th sample: z below 0 means too few sign changes."""
    s = np.sign(e[::step])
    s = s[s != 0]
    pos, neg = int((s > 0).sum()), int((s < 0).sum())
    n = pos + neg
    if pos == 0 or neg == 0 or n < 10:
        return {"runs": float(n > 0), "expected": float(n > 0), "z": 0.0, "p": 1.0, "kept": n}
    got = 1 + int((s[1:] != s[:-1]).sum())
    mean = 2 * pos * neg / n + 1
    var = (mean - 1) * (mean - 2) / (n - 1)
    z = (got - mean) / math.sqrt(var) if var > 0 else 0.0
    return {"runs": float(got), "expected": mean, "z": z, "p": _p_two_sided(z), "kept": n}


def regressors(times: np.ndarray, inputs: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Each input x as x, x squared and dx/dt."""
    out: dict[str, np.ndarray] = {}
    for name, x in inputs.items():
        out[name] = x
        out[f"{name}^2"] = x * x
        out[f"d{name}/dt"] = np.gradient(x, times)
    return out


def _follows(e: np.ndarray, regs: dict[str, np.ndarray], r_min: float, alpha: float) -> list:
    rows = []
    ranked = _rank(e)
    prepared = [
        (kind, a, float(np.std(a)), lag1(a)) for kind, a in (("pearson", e), ("spearman", ranked))
    ]
    for name, x in regs.items():
        for kind, a, sa, auto in prepared:
            c = _pair(a, _rank(x) if kind == "spearman" else x, sa, auto)
            c.update(input=name, kind=kind, suspect=abs(c["r"]) >= r_min and c["p"] < alpha)
            rows.append(c)
    return rows


def assess(
    times: np.ndarray,
    residual: np.ndarray,
    inputs: dict[str, np.ndarray],
    noise: np.ndarray | None = None,
    r_min: float = R_MIN,
    alpha: float = ALPHA,
) -> dict[str, Any]:
    """Both tests on one signal's residual; ``suspect`` is True when either flags."""
    e = np.asarray(residual, dtype=float)
    step = 3 * corr_length(np.asarray(noise, dtype=float)) if noise is not None else 1
    follows = _follows(e, regressors(times, inputs), r_min, alpha)
    run = runs(e, step)
    run["suspect"] = run["z"] < 0 and run["p"] < alpha
    reasons = [
        f"follows {c['input']} ({c['kind']} r={c['r']:+.2f})" for c in follows if c["suspect"]
    ]
    if run["suspect"]:
        reasons.append(f"long same-sign runs ({run['runs']:.0f} vs {run['expected']:.0f} expected)")
    return {
        "suspect": bool(reasons),
        "reasons": reasons,
        "lag1": lag1(e),
        "noise_corr_samples": step,
        "follows": follows,
        "runs": run,
        "thresholds": {"r_min": r_min, "alpha": alpha},
    }
