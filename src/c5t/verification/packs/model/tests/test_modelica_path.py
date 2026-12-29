"""Tests for the Modelica path: twins, session order, solver options, results."""

from __future__ import annotations

import re

import numpy as np
import pytest

from c5t.verification.packs.model.library import MODELICA_MODELS, PYTHON_MODELS
from c5t.verification.packs.model.modelica_path import (
    OMPythonSession,
    find_omc,
    run_modelica,
    simulation_options,
)
from c5t.verification.packs.model.python_path import run_python
from c5t.verification.packs.model.reference import REFERENCES
from c5t.verification.packs.model.result import ModelRunError, ToolMissingError
from c5t.verification.packs.model.solver import SolverSettings
from c5t.verification.packs.model.tests.conftest import FakeSession, requires_omc


def _factory(sessions: list[FakeSession]):
    def make(work_dir):
        session = FakeSession(work_dir)
        sessions.append(session)
        return session

    return make


def test_library_has_a_modelica_twin_for_each_python_model() -> None:
    assert set(MODELICA_MODELS) == set(PYTHON_MODELS)
    for name, model in MODELICA_MODELS.items():
        assert model.file.is_file()
        text = model.file.read_text("utf-8")
        assert f"model {name} " in text and f"end {name};" in text
        for param in model.defaults:
            assert re.search(rf"parameter [\w.]+ {param}\b(\([^)]*\))?\s*=", text), param
        for output in model.outputs:
            assert re.search(rf"output Modelica\.Units\.SI\.\w+ {output}\b", text), output


def test_adapter_drives_the_session_in_order() -> None:
    sessions: list[FakeSession] = []
    settings = SolverSettings(t_end=2.0, n_points=201, rtol=1e-7)
    run_modelica(MODELICA_MODELS["rc"], {"R": 20e3}, settings, _factory(sessions))
    calls = [name for name, _ in sessions[0].calls]
    assert calls == ["load", "set_parameters", "set_options", "simulate"]
    assert sessions[0].calls[0][1] == ("rc.mo", "rc", ("Modelica",))
    assert sessions[0].params == {"R": 20e3, "C": 100e-6, "V": 1.0}
    assert sessions[0].options == simulation_options(settings)


def test_options_map_solver_settings() -> None:
    options = simulation_options(SolverSettings(t_end=4.0, n_points=401, rtol=1e-6))
    assert options == {
        "startTime": 0.0,
        "stopTime": 4.0,
        "stepSize": 0.01,
        "tolerance": 1e-6,
        "solver": "dassl",
    }


def test_result_has_the_same_shape_as_the_python_path() -> None:
    settings = SolverSettings(t_end=1.0, n_points=101)
    mo = run_modelica(MODELICA_MODELS["msd"], None, settings, _factory([]))
    py = run_python(PYTHON_MODELS["msd"], None, settings)
    assert set(mo.series) == set(py.series)
    assert mo.units == py.units
    assert mo.time.shape == py.time.shape
    assert set(mo.meta.to_dict()) == set(py.meta.to_dict())
    assert mo.meta.path == "modelica"
    assert mo.meta.tool == "OpenModelica"
    assert mo.meta.licence == "OSMC-PL-1.8"
    assert mo.meta.solver["atol"] is None
    assert mo.meta.params_hash == py.meta.params_hash


def test_repeated_event_rows_are_resampled() -> None:
    settings = SolverSettings(t_end=1.0, n_points=11)
    mo = run_modelica(MODELICA_MODELS["rc"], None, settings, _factory([]))
    expected = REFERENCES["rc_step_charge"].fn(mo.time, mo.meta.params)["v_c"]
    assert np.allclose(mo.output("v_c"), expected, atol=1e-3)


def test_missing_tool_is_reported_as_missing() -> None:
    def missing(_work_dir):
        raise ToolMissingError("omc not found")

    with pytest.raises(ToolMissingError):
        run_modelica(MODELICA_MODELS["rc"], None, SolverSettings(t_end=1.0), missing)


def test_session_error_becomes_run_error() -> None:
    class Broken(FakeSession):
        def simulate(self) -> None:
            raise RuntimeError("Translation failed")

    with pytest.raises(ModelRunError, match="Translation failed"):
        run_modelica(MODELICA_MODELS["rc"], None, SolverSettings(t_end=1.0), Broken)


@pytest.mark.skipif(find_omc() is not None, reason="OpenModelica is installed here")
def test_real_session_without_omc_raises_tool_missing(tmp_path) -> None:
    with pytest.raises(ToolMissingError):
        OMPythonSession(tmp_path)


@requires_omc
@pytest.mark.parametrize(
    ("model", "ref", "output"),
    [
        ("rc", "rc_step_charge", "v_c"),
        ("msd", "msd_free_underdamped", "x"),
    ],
)
def test_real_openmodelica_matches_closed_form(model: str, ref: str, output: str) -> None:
    settings = SolverSettings(t_end=2.0, n_points=201, rtol=1e-8)
    result = run_modelica(MODELICA_MODELS[model], None, settings)
    expected = REFERENCES[ref].fn(result.time, result.meta.params)[output]
    assert np.max(np.abs(result.output(output) - expected)) < 1e-4
    assert "Modelica Standard Library" in result.meta.tool_version
