"""CMA-ES through pycma, with a fixed seed and the problem's bounds."""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from c5t.verification.packs.optimization.problems import Params, Problem
from c5t.verification.packs.optimization.result import ToolMissingError
from c5t.verification.packs.optimization.solver import SolverSettings


@dataclass(frozen=True)
class CmaOptions:
    seed: int = 1
    sigma0: float | None = None
    x0: tuple[float, ...] | None = None
    max_evals: int = 3000
    tolx: float = 1e-11
    tolfun: float = 1e-18
    residual_tol: float = 1e-7

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> CmaOptions:
        data = dict(data or {})
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown cma options: {sorted(unknown)}")
        if "x0" in data:
            data["x0"] = tuple(float(v) for v in data["x0"])
        opts = cls(**data)
        if opts.seed <= 0:
            raise ValueError("cma.seed must be a positive integer (pycma treats 0 as random)")
        return opts


@dataclass(frozen=True)
class CmaRun:
    x: list[float]
    f: float
    residual: float
    evaluations: int
    iterations: int
    stop: dict[str, Any]
    converged: bool
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _import_cma():
    try:
        import cma
    except ImportError as exc:  # pragma: no cover - exercised through a stub in tests
        raise ToolMissingError("pycma (cma) is not installed") from exc
    return cma


def run_cma(problem: Problem, params: Params, settings: SolverSettings, opts: CmaOptions) -> CmaRun:
    """Minimise the problem's simulated objective and report where CMA-ES stopped."""
    cma = _import_cma()
    x0 = list(opts.x0 or problem.x0)
    if len(x0) != len(problem.variables):
        raise ValueError(f"cma.x0 needs {len(problem.variables)} values")
    sigma0 = float(opts.sigma0 if opts.sigma0 is not None else problem.sigma0)
    cma_opts = {
        "seed": opts.seed,
        "verbose": -9,
        "bounds": [list(problem.lower), list(problem.upper)],
        "maxfevals": opts.max_evals,
        "tolx": opts.tolx,
        "tolfun": opts.tolfun,
        # pycma 4.6.0 raises "not yet initialized (dimension needed)" in 1-D with
        # bounds when it clips the step size to the bound-derived maxstd; with
        # maxstd = inf that clipping is off and the bounds still hold.
        "maxstd": math.inf,
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        es = cma.CMAEvolutionStrategy(x0, sigma0, cma_opts)
        es.optimize(lambda x: problem.objective(list(x), params, settings))
    best = [float(v) for v in es.result.xbest]
    residual = float(problem.residual(best, params, settings))
    return CmaRun(
        x=best,
        f=float(es.result.fbest),
        residual=residual,
        evaluations=int(es.result.evaluations),
        iterations=int(es.result.iterations),
        stop={str(k): _plain(v) for k, v in es.stop().items()},
        converged=abs(residual) <= opts.residual_tol,
        warnings=sorted({str(w.message).splitlines()[0] for w in caught}),
    )


def _plain(value: Any) -> Any:
    """Stop values can be numpy scalars or lists; make them JSON-friendly."""
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    try:
        return float(value)
    except (TypeError, ValueError):
        return str(value)
