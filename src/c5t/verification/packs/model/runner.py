"""Turn a JSON request into a run on the right path."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from c5t.verification.packs.model.delivered import delivered_model
from c5t.verification.packs.model.fmu_path import FmuModel, run_fmu
from c5t.verification.packs.model.modelica_path import ModelicaModel, SessionFactory, run_modelica
from c5t.verification.packs.model.python_path import PyModel, run_python
from c5t.verification.packs.model.result import SimResult
from c5t.verification.packs.model.reuse import FitCache
from c5t.verification.packs.model.solver import SolverSettings

PATHS = ("python", "modelica", "fmu")


@dataclass(frozen=True)
class Context:
    """Which models exist and how OpenModelica is reached. Tests swap these."""

    python_models: Mapping[str, PyModel]
    modelica_models: Mapping[str, ModelicaModel]
    session_factory: SessionFactory | None = None
    fit_cache: FitCache | None = None


@dataclass(frozen=True)
class RunRequest:
    path: str
    model: str
    params: dict[str, float]
    settings: SolverSettings
    fmu: dict[str, Any] = field(default_factory=dict)
    file: dict[str, Any] = field(default_factory=dict)


def default_context() -> Context:
    from c5t.verification.packs.model.library import MODELICA_MODELS, PYTHON_MODELS

    return Context(python_models=PYTHON_MODELS, modelica_models=MODELICA_MODELS)


def parse_request(data: Mapping[str, Any], path: str | None = None) -> RunRequest:
    """Read path, model, params, solver and fmu from the check input."""
    chosen = path or data.get("path", "python")
    if chosen not in PATHS:
        raise ValueError(f"path must be one of {PATHS}, got {chosen!r}")
    solver = dict(data.get("solver") or {})
    if "t_end" not in solver:
        raise ValueError("solver.t_end is required")
    params = {str(k): float(v) for k, v in (data.get("params") or {}).items()}
    return RunRequest(
        path=chosen,
        model=str(data["model"]),
        params=params,
        settings=SolverSettings.from_dict(solver),
        fmu=dict(data.get("fmu") or {}),
        file=dict(data.get("modelica_file") or {}),
    )


def execute(req: RunRequest, settings: SolverSettings, ctx: Context) -> SimResult:
    """Run ``req`` with ``settings`` (the request's own, or a tightened copy)."""
    if req.path == "python":
        return run_python(_lookup(ctx.python_models, req.model), req.params, settings)
    if req.path == "modelica":
        if req.file:
            model = delivered_model(req.model, req.file)
        else:
            model = _lookup(ctx.modelica_models, req.model)
        if ctx.fit_cache is not None:
            return ctx.fit_cache.run(model, req.params, settings)
        return run_modelica(model, req.params, settings, ctx.session_factory)
    return run_fmu(_fmu_model(req, ctx), req.params, settings)


def _lookup(models: Mapping[str, Any], name: str) -> Any:
    if name not in models:
        raise ValueError(f"unknown model {name!r}; known: {sorted(models)}")
    return models[name]


def _fmu_model(req: RunRequest, ctx: Context) -> FmuModel:
    """FMU file and lock from the request; outputs and units from the library twin."""
    if "file" not in req.fmu or "sha256" not in req.fmu:
        raise ValueError("fmu.file and fmu.sha256 are required for the fmu path")
    twin = ctx.modelica_models.get(req.model)
    outputs = dict(req.fmu.get("outputs") or (twin.outputs if twin else {}))
    if not outputs:
        raise ValueError("fmu.outputs is required when the model is not in the library")
    units = dict(req.fmu.get("param_units") or (twin.param_units if twin else {}))
    return FmuModel(
        name=req.model,
        file=Path(req.fmu["file"]),
        sha256=str(req.fmu["sha256"]),
        outputs=outputs,
        param_units=units,
        defaults=dict(twin.defaults) if twin else {},
    )
