"""Fit a shared parameter vector on two independent records without joining trajectories."""

from statistics import mean

import numpy as np

from c5t.verification.packs.model.block_validation import Drive, validate_blocks
from c5t.verification.packs.model.blocks import plan


def segments(u, y, dt):
    records = zip(u, y, strict=True) if isinstance(u, tuple) else [(u, y)]
    for x, z in records:
        yield Drive(x, dt, float(z[0]), float((z[1] - z[0]) / dt)), np.arange(len(z)) * dt, z


def paired_score(candidate, u, y, dt, n_init, options, fit):
    folds = [plan(len(target), n_init) for target in y]
    fits = []
    for group in zip(*folds, strict=True):
        xs = tuple(a[: f.fit_stop] for a, f in zip(u, group, strict=True))
        ys = tuple(a[: f.fit_stop] for a, f in zip(y, group, strict=True))
        fits.append(fit(candidate, xs, ys, dt, n_init, **options))

    def train(_x, _target, _period, seed):
        return lambda drive: candidate.simulate(fits[seed]["values"], drive)

    records = [validate_blocks(x, z, dt, n_init, train) for x, z in zip(u, y, strict=True)]
    return dict(
        name=candidate.name,
        parameters=len(candidate.prior),
        fits=fits,
        records=records,
        mean_rmse=mean(r["mean_rmse"] for r in records),
        protocol="paired-prefix-v1",
    )
