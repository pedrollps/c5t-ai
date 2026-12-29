"""Morris elementary effects through SALib, with a fixed seed.

SALib's unscaled effect is (Y(x + delta e_i) - Y(x)) / delta with delta measured
in the unit box, so for a near-linear output mu_i is about dY/dx_i * (ub_i - lb_i).
The check divides mu_i by the range to compare with the analytic derivative.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from c5t.verification.packs.optimization.result import ToolMissingError


@dataclass(frozen=True)
class MorrisOptions:
    trajectories: int = 20
    levels: int = 4
    seed: int = 1
    resamples: int = 100

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> MorrisOptions:
        data = dict(data or {})
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown morris options: {sorted(unknown)}")
        opts = cls(**{k: int(v) for k, v in data.items()})
        if opts.trajectories < 2 or opts.levels < 2 or opts.levels % 2:
            raise ValueError("morris needs trajectories >= 2 and an even number of levels >= 2")
        return opts


@dataclass(frozen=True)
class MorrisRun:
    names: list[str]
    mu: list[float]
    mu_star: list[float]
    sigma: list[float]
    mu_star_conf: list[float]
    evaluations: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _import_salib():
    try:
        from SALib.analyze import morris as analyze
        from SALib.sample import morris as sample
    except ImportError as exc:  # pragma: no cover - exercised through a stub in tests
        raise ToolMissingError("SALib is not installed") from exc
    return sample, analyze


def run_morris(
    func: Callable[[dict[str, float]], float],
    bounds: Mapping[str, tuple[float, float]],
    opts: MorrisOptions,
) -> MorrisRun:
    """Sample the box, evaluate ``func`` on each point, and analyse the effects."""
    sample, analyze = _import_salib()
    names = list(bounds)
    problem = {
        "num_vars": len(names),
        "names": names,
        "bounds": [list(bounds[n]) for n in names],
    }
    x = sample.sample(problem, opts.trajectories, num_levels=opts.levels, seed=opts.seed)
    y = np.array([func(dict(zip(names, row, strict=True))) for row in x], dtype=float)
    si = analyze.analyze(
        problem,
        x,
        y,
        num_resamples=opts.resamples,
        num_levels=opts.levels,
        seed=opts.seed,
    )
    return MorrisRun(
        names=names,
        mu=[float(v) for v in si["mu"]],
        mu_star=[float(v) for v in si["mu_star"]],
        sigma=[float(v) for v in si["sigma"]],
        mu_star_conf=[float(v) for v in si["mu_star_conf"]],
        evaluations=len(y),
    )
