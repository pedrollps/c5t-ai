"""Fit two physical candidates with the archived log-prior objective and refit the CV winner."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from c5t.verification.packs.model.block_validation import validate_blocks
from c5t.verification.packs.model.paired import paired_score, segments
from c5t.verification.packs.model.parsimony import choose
from c5t.verification.packs.model.resample import resample


@dataclass(frozen=True)
class Candidate:
    name: str
    equations: str
    prior: dict[str, float]
    simulate: Callable
    signed_scales: dict[str, float] | None = None


def _coordinates(candidate):
    prior = np.array(list(candidate.prior.values()), float)
    signed = candidate.signed_scales or {}
    scales = np.array([signed.get(k, 1.0) for k in candidate.prior], float)
    positive = np.array([k not in signed for k in candidate.prior], bool)
    if not prior.size or not np.isfinite(prior).all() or (prior[positive] <= 0).any():
        raise ValueError("expected finite priors, positive for log parameters")
    if signed.keys() - candidate.prior.keys() or not np.all(np.isfinite(scales) & (scales > 0)):
        raise ValueError("invalid signed parameter scale")
    center = prior / scales
    center[positive] = np.log(prior[positive])

    def decode(z):
        values = z * scales
        values[positive] = np.exp(z[positive])
        return dict(zip(candidate.prior, values.tolist(), strict=True))

    return center, decode


def fit(candidate, u, y, dt, n_init, scale, lam, budget):
    center, decode = _coordinates(candidate)
    traces = list(segments(u, y, dt))

    def errors(z):
        parts = [np.sqrt(lam) * (z - center)]
        for drive, grid, target in traces:
            t, values = candidate.simulate(decode(z), drive)
            err = (resample(t, values, grid) - target)[n_init:] / scale
            if not len(err):
                raise ValueError("no samples after initialization")
            parts.append(err / np.sqrt(len(traces) * len(err)))
        return np.concatenate(parts)

    return _solve(errors, center, decode, budget)


def _solve(errors, center, decode, budget):
    calls = 0
    best = (np.inf, center)

    class Exhausted(Exception):
        """All evaluations, including Jacobian columns, count toward the cap."""

    def residual(z):
        nonlocal calls, best
        if calls >= budget:
            raise Exhausted
        calls += 1
        vector = errors(z)
        objective = float(vector @ vector)
        if objective < best[0]:
            best = objective, z.copy()
        return vector

    # Absolute steps in dimensionless coordinates also perturb zero-centred signed terms.
    def jac(z):
        base = residual_cached[1]
        if not np.array_equal(z, residual_cached[0]):
            base = residual(z)
        return np.column_stack(
            [(residual(z + step) - base) / 0.001 for step in np.eye(len(z)) * 0.001]
        )

    residual_cached = [None, None]

    def evaluate(z):
        vector = residual(z)
        residual_cached[:] = [z.copy(), vector]
        return vector

    try:
        result = least_squares(evaluate, center, jac=jac, max_nfev=budget, xtol=1e-4, ftol=1e-4)
        converged = bool(result.success)
        if converged:
            best = float(result.fun @ result.fun), result.x
    except Exhausted:
        converged = False
    if not np.isfinite(best[0]):
        raise ValueError("fit failed")
    return {
        "values": decode(best[1]),
        "evaluations": calls,
        "converged": converged,
        "objective": best[0],
    }


def _score(candidate, u, y, dt, n_init, options, task):
    if task == "ced":
        return paired_score(candidate, u, y, dt, n_init, options, fit)
    fits = []

    def train(x, target, period, _seed):
        params = fit(candidate, x, target, period, n_init, **options)
        fits.append(params)
        return lambda drive: candidate.simulate(params["values"], drive)

    result = validate_blocks(u, y, dt, n_init, train, task=task)
    return dict(result, name=candidate.name, parameters=len(candidate.prior), fits=fits)


def _options(first, second, scale, lam, budget):
    eq = {"".join(c.equations.split()) for c in (first, second)}
    if "" in eq or len(eq) != 2 or first.name == second.name:
        raise ValueError("need two distinct structures")
    if not (0 < scale < np.inf and 0 < lam < np.inf and budget >= 2):
        raise ValueError("invalid fit settings")
    return {"scale": scale, "lam": lam, "budget": budget}


def tournament(first, second, u, y, dt, n_init, *, scale, lam, budget, task=None, preview=None):
    options = _options(first, second, scale, lam, budget)
    if task != "ced":
        u, y = np.asarray(u, float), np.asarray(y, float)
    scores = [_score(c, u, y, dt, n_init, options, task) for c in (first, second)]
    receipt = choose(*scores)
    winner = first if receipt["kept"] == first.name else second
    # No preview information enters the fold fits or the selection decision.
    previous = preview() if preview is not None and winner is first else None
    receipt["final_fit"] = previous or fit(winner, u, y, dt, n_init, **options)
    receipt["preview_reused"] = bool(previous)
    receipt["settings"] = options
    return winner, receipt
