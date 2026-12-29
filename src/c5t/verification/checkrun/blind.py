"""Prepare the official independent CED and Wiener-Hammerstein records after terms review."""

import hashlib
import math

import numpy as np

FORMATS = {
    "ced": ("CED", ("low", "high"), 10, "ticks/s", 1.0),
    "wiener_hammerstein": ("WienerHammerBenchMark", ("test",), 50, "mV", 1000.0),
}


def authorize(task, review):
    if review.get("task") != task or review.get("approved") is not True:
        raise ValueError("dataset use has not been approved")
    for name in ("source", "terms", "reviewer", "date", "permitted_use", "citation"):
        if not isinstance(review.get(name), str) or not review[name].strip():
            raise ValueError("incomplete terms review: " + name)


def vectors(item, dt, n):
    u, y = np.asarray(item.u, float), np.asarray(item.y, float)
    if u.ndim != 1 or u.shape != y.shape or len(y) <= n:
        raise ValueError("expected one complete SISO record")
    if float(item.sampling_time) != dt or not np.isfinite([u, y]).all():
        raise ValueError("inconsistent sampling or nonfinite input")
    return u, y


def write_train(path, item, dt, n):
    u, y = vectors(item, dt, n)
    t = np.arange(len(u)) * dt
    np.savetxt(
        path, np.column_stack((t, u, y)), delimiter=",", header="time,u,y", comments="", fmt="%.17g"
    )
    np.savetxt(
        path.with_name(path.stem + "_u.txt"),
        np.column_stack((t, u)),
        header=f"#1\ndouble u({len(t)},2)",
        comments="",
        fmt="%.17g",
    )


def prepare(task, folder, review, loader=None):
    authorize(task, review)
    name, labels, n, unit, _ = FORMATS[task]
    if loader is None:
        import nonlinear_benchmarks as loader
    train = folder / "train"
    train.mkdir(parents=True)
    private = folder / "private"
    private.mkdir(mode=0o700)
    a, b = getattr(loader, name)()
    xs, ys = (a, b) if task == "ced" else ((a,), (b,))
    dt = float(xs[0].sampling_time)
    if not 0 < dt < math.inf:
        raise ValueError("invalid sample period")
    hashes = {}
    for label, fit, test in zip(labels, xs, ys, strict=True):
        if test.state_initialization_window_length != n:
            raise ValueError("official initialization changed")
        write_train(train / ("high.csv" if label == "high" else "train.csv"), fit, dt, n)
        u, y = vectors(test, dt, n)
        path = private / (label + ".npz")
        np.savez(path, u=u, y=y)
        hashes[label] = hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(
        dt=dt,
        tests=list(labels),
        unit=unit,
        n_init=n,
        training=str(train.resolve()),
        private=str(private.resolve()),
        locked=hashes,
        license_review=review,
    )


def score(task, y, pred):
    _, _, n, _, scale = FORMATS[task]
    y, pred = np.asarray(y, float), np.asarray(pred, float)
    if pred.shape != y.shape or y.ndim != 1 or len(y) <= n or not np.isfinite([pred, y]).all():
        raise ValueError("incomplete or invalid prediction")
    rmse = float(np.sqrt(np.mean((pred[n:] - y[n:]) ** 2)) * scale)
    if not math.isfinite(rmse):
        raise ValueError("nonfinite score")
    return rmse
