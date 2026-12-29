"""Modelica path: OpenModelica compiles and runs the model through OMPython.

All calls to OMPython sit in :class:`OMPythonSession`, so a change in the
OMPython API touches one class. Tests pass a fake session through
``session_factory``.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from c5t.verification.packs.model.hashing import params_hash, sha256_file
from c5t.verification.packs.model.params import merge_params
from c5t.verification.packs.model.resample import resample
from c5t.verification.packs.model.result import Meta, ModelRunError, SimResult, ToolMissingError
from c5t.verification.packs.model.solver import SolverSettings

DEFAULT_METHOD = "dassl"
OPENMODELICA_LICENCE = "OSMC-PL-1.8"


@dataclass(frozen=True)
class ModelicaModel:
    """A Modelica class, the file that holds it and the libraries it loads."""

    name: str
    file: Path
    outputs: dict[str, str]
    param_units: dict[str, str]
    defaults: dict[str, float]
    libraries: tuple[str, ...] = ("Modelica",)


class ModelicaSession(Protocol):
    """The few OpenModelica operations the adapter needs."""

    def load(self, model_file: Path, model_name: str, libraries: tuple[str, ...]) -> None: ...

    def set_parameters(self, params: Mapping[str, float]) -> None: ...

    def set_options(self, options: Mapping[str, object]) -> None: ...

    def simulate(self) -> None: ...

    def solutions(self, names: list[str]) -> np.ndarray: ...

    def version(self) -> str: ...


SessionFactory = Callable[[Path], ModelicaSession]


def find_omc() -> str | None:
    """Path to the omc executable, from PATH or OPENMODELICAHOME, or None."""
    found = shutil.which("omc")
    if found:
        return found
    home = os.environ.get("OPENMODELICAHOME")
    if not home:
        return None
    for name in ("omc", "omc.exe"):
        candidate = Path(home) / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return None


class OMPythonSession:
    """OMPython 4.1 or newer (ModelicaSystemOMC; 4.0.x does not have it)."""

    def __init__(self, work_dir: Path) -> None:
        try:
            from OMPython import ModelicaSystemOMC
        except ImportError as exc:
            raise ToolMissingError("OMPython is not installed") from exc
        if find_omc() is None:
            raise ToolMissingError("OpenModelica (omc) not found on PATH or OPENMODELICAHOME")
        self._work_dir = work_dir
        self._mod = ModelicaSystemOMC(work_directory=work_dir.as_posix())

    def close(self) -> None:
        """Release the Windows working directory before temporary files are removed."""
        if os.name == "nt":
            self._mod.sendExpression(f'cd("{self._work_dir.parent.as_posix()}")')
        del self._mod

    def load(self, model_file: Path, model_name: str, libraries: tuple[str, ...]) -> None:
        self._mod.model(
            model_name=model_name, model_file=str(model_file), libraries=list(libraries)
        )

    def set_parameters(self, params: Mapping[str, float]) -> None:
        self._mod.setParameters(**{k: repr(float(v)) for k, v in params.items()})

    def set_options(self, options: Mapping[str, object]) -> None:
        self._mod.setSimulationOptions(**{k: str(v) for k, v in options.items()})

    def simulate(self) -> None:
        # Never read an earlier successful trajectory if this invocation fails.
        for previous in self._work_dir.glob("*_res.mat"):
            previous.unlink()
        self._mod.simulate()

    def solutions(self, names: list[str]) -> np.ndarray:
        return np.asarray(self._mod.getSolutions(names), dtype=float)

    def version(self) -> str:
        omc = str(self._mod.sendExpression("getVersion()"))
        msl = str(self._mod.sendExpression("getVersion(Modelica)"))
        return f"{omc}; Modelica Standard Library {msl}"


def default_session_factory(work_dir: Path) -> ModelicaSession:
    if library := os.getenv("C5T_OMC_MSL"):
        from c5t.verification.packs.model.offline import OfflineSession

        compiler = find_omc()
        if not compiler:
            raise ToolMissingError("OpenModelica not installed")
        return OfflineSession(work_dir, compiler, library)
    return OMPythonSession(work_dir)


def simulation_options(settings: SolverSettings) -> dict[str, object]:
    """OpenModelica options. OpenModelica has one tolerance, so atol is not used."""
    return {
        "startTime": 0.0,
        "stopTime": settings.t_end,
        "stepSize": settings.output_step,
        "tolerance": settings.rtol,
        "solver": settings.method or DEFAULT_METHOD,
    }


def run_modelica(
    model: ModelicaModel,
    params: Mapping[str, float] | None,
    settings: SolverSettings,
    session_factory: SessionFactory | None = None,
) -> SimResult:
    """Compile and run a Modelica model and return its outputs on the settings grid."""
    p = merge_params(model.defaults, params)
    factory = session_factory or default_session_factory
    outputs = list(model.outputs)
    with tempfile.TemporaryDirectory(prefix="c5t-model-") as tmp:
        session = factory(Path(tmp))
        try:
            data = _simulate(session, model, p, settings, outputs)
            version = session.version()
        except ToolMissingError:
            raise
        except Exception as exc:
            raise ModelRunError(f"OpenModelica run of {model.name} failed: {exc}") from exc
        finally:
            if isinstance(session, OMPythonSession):
                session.close()
    return _to_result(model, p, settings, data, outputs, version)


def _simulate(
    session: ModelicaSession,
    model: ModelicaModel,
    p: Mapping[str, float],
    settings: SolverSettings,
    outputs: list[str],
) -> np.ndarray:
    session.load(model.file, model.name, model.libraries)
    return simulate_loaded(session, p, settings, outputs)


def simulate_loaded(session, p, settings, outputs) -> np.ndarray:
    """Reset every parameter and simulation option before a fresh invocation."""
    session.set_parameters(p)
    session.set_options(simulation_options(settings))
    if hasattr(session, "select_outputs"):
        session.select_outputs(outputs)
    session.simulate()
    data = session.solutions(["time", *outputs])
    if data.ndim != 2 or data.shape[0] != len(outputs) + 1:
        raise ModelRunError(f"unexpected solution shape {data.shape}")
    return data


def _to_result(
    model: ModelicaModel,
    p: dict[str, float],
    settings: SolverSettings,
    data: np.ndarray,
    outputs: list[str],
    version: str,
) -> SimResult:
    grid = settings.grid
    try:
        series = {name: resample(data[0], data[i + 1], grid) for i, name in enumerate(outputs)}
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ModelRunError(f"invalid trajectory from {model.name}: {exc}") from exc
    solver = settings.to_dict() | {
        "method": settings.method or DEFAULT_METHOD,
        "atol": None,
        "note": "OpenModelica uses one tolerance (rtol); output resampled to the grid",
    }
    meta = Meta(
        path="modelica",
        tool="OpenModelica",
        tool_version=version,
        licence=OPENMODELICA_LICENCE,
        model_name=model.name,
        model_hash=sha256_file(model.file),
        params_hash=params_hash(p),
        params=p,
        param_units=dict(model.param_units),
        solver=solver,
    )
    return SimResult(time=grid, series=series, units=dict(model.outputs), meta=meta)
