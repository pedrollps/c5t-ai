"""Tests for the Python models against closed-form answers and fixture numbers."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from c5t.verification.packs.model.library import PYTHON_MODELS
from c5t.verification.packs.model.python_path import run_python
from c5t.verification.packs.model.reference import REFERENCES
from c5t.verification.packs.model.result import ModelRunError
from c5t.verification.packs.model.solver import SolverSettings


def test_rc_matches_closed_form() -> None:
    result = run_python(PYTHON_MODELS["rc"], None, SolverSettings(t_end=5.0))
    expected = REFERENCES["rc_step_charge"].fn(result.time, result.meta.params)["v_c"]
    assert np.max(np.abs(result.output("v_c") - expected)) < 1e-7


def test_rc_fixture_numbers() -> None:
    """FX-RC: tau = 1 s, v(tau) / V = 0.632."""
    result = run_python(PYTHON_MODELS["rc"], {"V": 1.0}, SolverSettings(t_end=1.0, n_points=11))
    assert result.output("v_c")[-1] == pytest.approx(1 - np.exp(-1), abs=1e-8)
    assert round(float(result.output("v_c")[-1]), 3) == 0.632


@pytest.mark.parametrize("name", ["x", "v"])
def test_msd_matches_closed_form(name: str) -> None:
    result = run_python(PYTHON_MODELS["msd"], None, SolverSettings(t_end=3.0))
    expected = REFERENCES["msd_free_underdamped"].fn(result.time, result.meta.params)[name]
    peak = float(np.max(np.abs(expected)))
    assert np.max(np.abs(result.output(name) - expected)) < 1e-7 * max(peak, 1.0)


def test_msd_overshoot_fixture() -> None:
    """FX-MSD: zeta 0.1 gives a 72.9 % first overshoot (first negative peak of x)."""
    result = run_python(PYTHON_MODELS["msd"], None, SolverSettings(t_end=0.6, n_points=6001))
    assert -float(np.min(result.output("x"))) == pytest.approx(0.729, abs=1e-3)


def test_metadata_is_complete() -> None:
    result = run_python(PYTHON_MODELS["rc"], None, SolverSettings(t_end=1.0))
    meta = result.meta
    assert meta.path == "python"
    assert meta.tool == "scipy.integrate.solve_ivp"
    assert meta.tool_version
    assert meta.licence == "BSD-3-Clause"
    assert meta.model_hash.startswith("sha256:")
    assert meta.params_hash.startswith("sha256:")
    assert meta.param_units == {"R": "ohm", "C": "F", "V": "V"}
    assert {"rtol", "atol", "method", "t_end", "n_points", "nfev"} <= set(meta.solver)
    assert result.units == {"v_c": "V"}


def test_params_hash_tracks_params() -> None:
    a = run_python(PYTHON_MODELS["rc"], None, SolverSettings(t_end=1.0)).meta
    b = run_python(PYTHON_MODELS["rc"], None, SolverSettings(t_end=1.0)).meta
    c = run_python(PYTHON_MODELS["rc"], {"R": 20e3}, SolverSettings(t_end=1.0)).meta
    assert a.params_hash == b.params_hash
    assert a.params_hash != c.params_hash
    assert a.model_hash == c.model_hash


def test_unknown_parameter_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown parameter"):
        run_python(PYTHON_MODELS["rc"], {"Rr": 1.0}, SolverSettings(t_end=1.0))


def test_solver_failure_raises_run_error() -> None:
    """y' = y^2 from y(0) = 1 blows up at t = 1, so the solver cannot reach t = 2."""
    blow_up = replace(
        PYTHON_MODELS["rc"],
        name="blow_up",
        rhs=lambda _t, y, _p: y**2,
        initial=lambda _p: np.array([1.0]),
    )
    with pytest.raises(ModelRunError, match="solve_ivp failed"):
        run_python(blow_up, None, SolverSettings(t_end=2.0))


def test_result_to_dict_round_trips_shapes() -> None:
    result = run_python(PYTHON_MODELS["msd"], None, SolverSettings(t_end=1.0, n_points=5))
    data = result.to_dict()
    assert len(data["time"]) == 5
    assert set(data["series"]) == {"x", "v"}
    assert data["meta"]["model_name"] == "msd"


@pytest.mark.parametrize("values", [[], [1.0, 2.0], [1.0, 2.0, np.nan]])
def test_observation_must_be_complete_and_finite(values):
    model = replace(PYTHON_MODELS["rc"], observe=lambda *_: {"v_c": values})
    with pytest.raises(ModelRunError, match="invalid output"):
        run_python(model, None, SolverSettings(t_end=1.0, n_points=3))
