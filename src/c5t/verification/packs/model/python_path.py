"""Python path: equations written in Python, integrated with SciPy solve_ivp."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np

from c5t.verification.packs.model.hashing import params_hash, sha256_file
from c5t.verification.packs.model.params import merge_params
from c5t.verification.packs.model.result import Meta, ModelRunError, SimResult
from c5t.verification.packs.model.solver import SolverSettings

DEFAULT_METHOD = "DOP853"
SCIPY_LICENCE = "BSD-3-Clause"

Rhs = Callable[[float, np.ndarray, Mapping[str, float]], np.ndarray]
Initial = Callable[[Mapping[str, float]], np.ndarray]
Observe = Callable[[np.ndarray, np.ndarray, Mapping[str, float]], dict[str, np.ndarray]]


@dataclass(frozen=True)
class PyModel:
    """A model written as first-order ODEs in Python.

    ``rhs`` gives dy/dt, ``initial`` gives y(0), ``observe`` maps the state
    history (shape n_states x n_times) to named outputs. ``source_file`` is the
    file hashed into the receipt, so a change to the equations changes the hash.
    """

    name: str
    outputs: dict[str, str]
    param_units: dict[str, str]
    defaults: dict[str, float]
    rhs: Rhs
    initial: Initial
    observe: Observe
    source_file: str


def run_python(
    model: PyModel, params: Mapping[str, float] | None, settings: SolverSettings
) -> SimResult:
    """Integrate ``model`` and return its outputs on the settings grid."""
    import scipy  # 0.3 s at start: loaded only when a Python model runs
    from scipy.integrate import solve_ivp

    p = merge_params(model.defaults, params)
    method = settings.method or DEFAULT_METHOD
    kwargs = {"max_step": settings.max_step} if settings.max_step > 0 else {}
    sol = solve_ivp(
        lambda t, y: model.rhs(t, y, p),
        (0.0, settings.t_end),
        model.initial(p),
        method=method,
        t_eval=settings.grid,
        rtol=settings.rtol,
        atol=settings.atol,
        **kwargs,
    )
    if not sol.success:
        raise ModelRunError(f"solve_ivp failed for {model.name}: {sol.message}")
    if not np.array_equal(sol.t, settings.grid):
        raise ModelRunError(f"incomplete trajectory from {model.name}")
    series = {k: np.asarray(v, dtype=float) for k, v in model.observe(sol.t, sol.y, p).items()}
    _validate_outputs(model, sol.t, series)
    solver = settings.to_dict() | {"method": method, "nfev": int(sol.nfev)}
    meta = Meta(
        path="python",
        tool="scipy.integrate.solve_ivp",
        tool_version=scipy.__version__,
        licence=SCIPY_LICENCE,
        model_name=model.name,
        model_hash=sha256_file(model.source_file),
        params_hash=params_hash(p),
        params=p,
        param_units=dict(model.param_units),
        solver=solver,
    )
    return SimResult(time=np.asarray(sol.t), series=series, units=dict(model.outputs), meta=meta)


def _validate_outputs(model: PyModel, time: np.ndarray, series: dict[str, np.ndarray]) -> None:
    for name in model.outputs:
        values = series.get(name)
        if values is None or values.shape != time.shape or not np.isfinite(values).all():
            raise ModelRunError(f"invalid output {name!r} from {model.name}")
