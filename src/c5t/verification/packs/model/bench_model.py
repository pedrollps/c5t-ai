"""Bind a trusted BenchModel template to runner-owned input tables and cached simulations."""

import json
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from c5t.verification.packs.model.modelica_path import ModelicaModel, default_session_factory
from c5t.verification.packs.model.reuse import FitCache
from c5t.verification.packs.model.solver import SolverSettings
from c5t.verification.packs.model.tournament import Candidate

try:
    from c5t.core import native_io
except ImportError:  # Independently installed packs can have an older c5t-core.
    native_io = None


def render(source, params):
    for name, value in params.items():
        marker = "@" + name + "@"
        if not name.isidentifier() or source.count(marker) != 1 or not np.isfinite(value):
            raise ValueError(f"expected one numeric parameter marker for {name}")
        source = source.replace(marker, repr(float(value)))
    return source


def equations(source):
    stripped = re.sub(r"//[^\n]*|/\*.*?\*/", "", source, flags=re.S)
    parts = re.split(r"\bequation\b", stripped, maxsplit=1)
    if len(parts) != 2:
        raise ValueError("expected physical equations")
    return parts[1]


def write_table(path, rows):
    n = len(rows)
    header = f"#1\ndouble u({n},2)"
    if (
        8192 <= n <= 2_000_000
        and rows.dtype == np.dtype("<f8")
        and rows.shape == (n, 2)
        and native_io is not None
        and native_io.enabled()
    ):
        payload = n.to_bytes(8, "little") + rows.tobytes()
        data = native_io.transform("table1", payload=payload)
        if data and data.startswith(header.encode() + b"\n") and data.count(b"\n") == n + 2:
            path.write_bytes(data)
            return
    np.savetxt(path, rows, header=header, comments="", fmt="%.17g")


class Simulator:
    """One table per candidate, rewritten on every change of excitation or sampling period."""

    def __init__(self, cache, model, path):
        self.cache = cache
        self.model = model
        self.path = path
        self.last = None

    def __call__(self, params, drive):
        key = drive.dt, drive.u.tobytes()
        n = len(drive.u)
        if key != self.last:
            rows = np.column_stack((np.arange(n) * drive.dt, drive.u))
            write_table(self.path, rows)
            self.last = key
        settings = SolverSettings((n - 1) * drive.dt, n, rtol=1e-6)
        values = dict(params, y0=drive.y0, dy0=drive.dy0)
        result = self.cache.run(self.model, values, settings)
        return result.time, result.output("y")


@contextmanager
def bind(source, spec, factory=default_session_factory):
    """Use only inside the isolated model worker. The template supplies parameter defaults."""
    prior = spec["prior"]
    if {"y0", "dy0", "inputFile"} & prior.keys():
        raise ValueError("initialization and drive belong to runner")
    with TemporaryDirectory(prefix="c5t-bench-") as tmp:
        root = Path(tmp)
        path = root / "u.txt"
        file = root / "Trial.mo"
        extension = (
            "\nmodel Trial extends BenchModel(inputFile="
            + json.dumps(path.as_posix())
            + "); end Trial;\n"
        )
        file.write_text(render(source, prior) + extension, "utf-8")
        defaults = dict(prior, y0=0.0, dy0=0.0)
        model = ModelicaModel("Trial", file, {"y": spec["unit"]}, {}, defaults)
        with FitCache(factory, runtime=frozenset(defaults), resources=(path,)) as cache:
            yield Candidate(
                spec["name"],
                equations(source),
                prior,
                Simulator(cache, model, path),
                spec.get("signed_scales"),
            )
