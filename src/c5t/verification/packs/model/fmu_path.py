"""FMU path: FMPy runs a Functional Mock-up Unit locked by its SHA-256."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from c5t.verification.packs.model.hashing import params_hash, sha256_file
from c5t.verification.packs.model.params import merge_params
from c5t.verification.packs.model.resample import resample
from c5t.verification.packs.model.result import Meta, ModelRunError, SimResult, ToolMissingError
from c5t.verification.packs.model.solver import SolverSettings

FMPY_LICENCE = "BSD-2-Clause"


class HashMismatchError(ModelRunError):
    """The FMU on disk is not the one the lock names."""


@dataclass(frozen=True)
class FmuModel:
    """An FMU file, the hash it must have, and the outputs to read."""

    name: str
    file: Path
    sha256: str
    outputs: dict[str, str]
    param_units: dict[str, str]
    defaults: dict[str, float] = field(default_factory=dict)


def run_fmu(
    model: FmuModel, params: Mapping[str, float] | None, settings: SolverSettings
) -> SimResult:
    """Check the FMU hash, run it with FMPy and return its outputs on the settings grid."""
    actual = sha256_file(model.file)
    expected = model.sha256 if model.sha256.startswith("sha256:") else "sha256:" + model.sha256
    if actual != expected:
        raise HashMismatchError(f"FMU {model.file} has {actual}, lock says {expected}")
    try:
        import fmpy
    except ImportError as exc:
        raise ToolMissingError("FMPy is not installed") from exc
    given = {k: float(v) for k, v in (params or {}).items()}
    p = merge_params(model.defaults, given) if model.defaults else given
    try:
        kind = fmi_type(model.file)
        rows = fmpy.simulate_fmu(
            str(model.file),
            fmi_type=kind,
            start_time=0.0,
            stop_time=settings.t_end,
            relative_tolerance=settings.rtol,
            output_interval=settings.output_step,
            start_values=p,
            output=list(model.outputs),
        )
    except Exception as exc:
        raise ModelRunError(f"FMPy run of {model.name} failed: {exc}") from exc
    return _to_result(model, p, settings, rows, actual, fmpy.__version__, kind)


def fmi_type(path: Path) -> str:
    """Model exchange when the FMU has it, so FMPy's solver and our tolerances run it.

    Left to itself FMPy picks co-simulation, where the FMU's own fixed-step solver runs and
    the locked tolerances do nothing (the FMI 3 Dahlquist unit then gives 0.107 for 0.135).
    """
    from fmpy import read_model_description

    md = read_model_description(str(path))
    return "ModelExchange" if md.modelExchange is not None else "CoSimulation"


def _to_result(
    model: FmuModel,
    p: dict[str, float],
    settings: SolverSettings,
    rows: np.ndarray,
    model_hash: str,
    version: str,
    kind: str = "ModelExchange",
) -> SimResult:
    grid = settings.grid
    try:
        series = {name: resample(rows["time"], rows[name], grid) for name in model.outputs}
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ModelRunError(f"invalid trajectory from {model.name}: {exc}") from exc
    if kind == "ModelExchange":
        method = settings.method or "CVode"
        note = "model exchange with FMPy's solver; output resampled to the grid"
    else:
        method = "the FMU's own solver"
        note = "co-simulation only: the FMU's own solver runs, rtol is not used"
    solver = settings.to_dict() | {"method": method, "atol": None, "fmi_type": kind, "note": note}
    meta = Meta(
        path="fmu",
        tool="FMPy",
        tool_version=version,
        licence=FMPY_LICENCE,
        model_name=model.name,
        model_hash=model_hash,
        params_hash=params_hash(p),
        params=p,
        param_units=dict(model.param_units),
        solver=solver,
    )
    return SimResult(time=grid, series=series, units=dict(model.outputs), meta=meta)
