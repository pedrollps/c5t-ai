"""Tests for the FMU path: hash checked before running, defaults from the twin."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

from c5t.verification.packs.model.fmu_path import FmuModel, HashMismatchError, run_fmu
from c5t.verification.packs.model.hashing import sha256_file
from c5t.verification.packs.model.solver import SolverSettings


def _model(path, sha: str) -> FmuModel:
    return FmuModel(
        name="rc", file=path, sha256=sha, outputs={"v_c": "V"}, param_units={"R": "ohm"}
    )


def test_hash_mismatch_stops_before_running(tmp_path) -> None:
    fmu = tmp_path / "rc.fmu"
    fmu.write_bytes(b"not the locked file")
    with pytest.raises(HashMismatchError):
        run_fmu(_model(fmu, "sha256:" + "0" * 64), None, SolverSettings(t_end=1.0))


@pytest.mark.skipif(importlib.util.find_spec("fmpy") is None, reason="FMPy not installed")
def test_matching_hash_reaches_fmpy(tmp_path) -> None:
    """A file with the right hash passes the lock; FMPy then rejects the non-FMU."""
    from c5t.verification.packs.model.result import ModelRunError

    fmu = tmp_path / "rc.fmu"
    fmu.write_bytes(b"locked but not a real FMU")
    with pytest.raises(ModelRunError, match="FMPy run of rc failed"):
        run_fmu(_model(fmu, sha256_file(fmu)), None, SolverSettings(t_end=1.0))


def test_bare_hex_hash_is_accepted(tmp_path) -> None:
    fmu = tmp_path / "rc.fmu"
    fmu.write_bytes(b"x")
    bare = sha256_file(fmu).removeprefix("sha256:")
    with pytest.raises(Exception) as info:
        run_fmu(_model(fmu, bare), None, SolverSettings(t_end=1.0))
    assert not isinstance(info.value, HashMismatchError)


def test_fmu_takes_defaults_from_the_library_twin(tmp_path) -> None:
    from c5t.verification.packs.model.runner import RunRequest, _fmu_model, default_context

    req = RunRequest(
        path="fmu",
        model="rc",
        params={},
        settings=SolverSettings(t_end=1.0),
        fmu={"file": str(tmp_path / "rc.fmu"), "sha256": "0" * 64},
    )
    model = _fmu_model(req, default_context())
    assert model.defaults == {"R": 10e3, "C": 100e-6, "V": 1.0}
    assert model.outputs == {"v_c": "V"}


_REF = os.environ.get("C5T_REF_FMUS", "")


@pytest.mark.skipif(
    importlib.util.find_spec("fmpy") is None or not _REF,
    reason="FMPy or the Reference FMUs (C5T_REF_FMUS) missing",
)
def test_fmi3_reference_unit_matches_closed_form() -> None:
    """FMI 3 works: the Modelica Association's Dahlquist FMU gives x(t) = exp(-k t)."""
    fmu = Path(_REF) / "3.0" / "Dahlquist.fmu"
    model = FmuModel(
        name="dahlquist",
        file=fmu,
        sha256=sha256_file(fmu),
        outputs={"x": "1"},
        param_units={"k": "1/s"},
    )
    res = run_fmu(model, {"k": 2.0}, SolverSettings(t_end=1.0, n_points=11))
    x = np.asarray(res.series["x"])
    assert np.allclose(x, np.exp(-2.0 * np.asarray(res.time)), rtol=1e-3, atol=1e-4)


@pytest.mark.skipif(
    importlib.util.find_spec("fmpy") is None or not _REF,
    reason="FMPy or the Reference FMUs (C5T_REF_FMUS) missing",
)
def test_fmu_with_both_kinds_runs_as_model_exchange() -> None:
    from c5t.verification.packs.model.fmu_path import fmi_type

    for version in ("2.0", "3.0"):
        assert fmi_type(Path(_REF) / version / "Dahlquist.fmu") == "ModelExchange"


def test_short_fmu_does_not_pad_last_value(tmp_path):
    from c5t.verification.packs.model.fmu_path import _to_result
    from c5t.verification.packs.model.result import ModelRunError

    rows = np.array([(0, 1), (0.9999, 1)], dtype=[("time", float), ("v_c", float)])
    model = _model(tmp_path / "stand-in.fmu", "unused")
    with pytest.raises(ModelRunError, match="incomplete trajectory"):
        _to_result(model, {}, SolverSettings(t_end=1.0), rows, "unused", "fixture")
