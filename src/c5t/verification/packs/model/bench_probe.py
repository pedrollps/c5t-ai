"""Compare fresh rendered BenchModel runs with runtime overrides on development training data."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from c5t.verification.packs.model.bench_model import bind, render
from c5t.verification.packs.model.block_validation import Drive
from c5t.verification.packs.model.modelica_path import default_session_factory


def _drive(record, dt):
    y = record["y"]
    return Drive(record["u"], dt, float(y[0]), float((y[1] - y[0]) / dt))


def _cases(train, dt, spec, changed):
    record = np.genfromtxt(train, delimiter=",", names=True)
    if not np.isfinite(dt) or dt <= 0 or len(record) < 8:
        raise ValueError("need a positive sampling period and at least eight samples")
    if not np.allclose(record["time"], np.arange(len(record)) * dt, rtol=0, atol=dt * 1e-3):
        raise ValueError("wrong training grid")
    prior = spec["prior"]
    if changed.keys() != prior.keys() or prior == changed:
        raise ValueError("supply a different physical parameter vector with the same keys")
    full = _drive(record, dt)
    tail = _drive(record[len(record) // 2 :], dt)
    return [(prior, full), (changed, full), (changed, tail), (prior, full)]


def probe(train, source, spec, dt, changed, factory=default_session_factory):
    cases = _cases(train, dt, spec, changed)
    results = []
    versions = set()
    start = perf_counter()
    for params, drive in cases:
        with bind(render(source, params), dict(spec, prior={}), factory) as c:
            results.append(c.simulate({}, drive))
            versions.add(c.simulate.cache.version)
    cold = perf_counter() - start
    if np.array_equal(results[0][1], results[1][1]):
        raise ValueError("inconclusive probe, choose a parameter that changes y")
    start = perf_counter()
    with bind(source, spec, factory) as c:
        reused = [c.simulate(params, drive) for params, drive in cases]
        cache = c.simulate.cache
        versions.add(cache.version)
        counts = cache.counts()
    warm = perf_counter() - start
    if len(versions) != 1 or counts != {"loads": 1, "runs": 3, "hits": 1}:
        raise ValueError("unexpected tool version or cache behavior")
    errors = []
    for (t, y), (grid, pred) in zip(results, reused, strict=True):
        np.testing.assert_array_equal(t, grid)
        np.testing.assert_allclose(y, pred, rtol=1e-10, atol=1e-12, equal_nan=False)
        errors.append(float(np.max(abs(y - pred))))
    return dict(
        tool_version=versions.pop(),
        fresh_seconds=cold,
        reuse_seconds=warm,
        ratio=cold / warm,
        fresh_loads=len(results),
        reuse=counts,
        max_abs_errors=errors,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("train", "template", "spec", "changed"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--dt", type=float, required=True)
    args = parser.parse_args()
    answer = probe(
        args.train,
        args.template.read_text("utf-8"),
        json.loads(args.spec.read_text("utf-8")),
        args.dt,
        json.loads(args.changed.read_text("utf-8")),
    )
    print(json.dumps(answer, allow_nan=False))


if __name__ == "__main__":
    main()
