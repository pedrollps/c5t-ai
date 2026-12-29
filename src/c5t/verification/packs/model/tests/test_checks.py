"""Tests for the model checks: verdicts, mutants fail, no reference is indeterminate."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from c5t.verification.packs.model.checks import CHECKS, check_paths_agree, check_reference, decide
from c5t.verification.packs.model.library import MODELICA_MODELS, PYTHON_MODELS
from c5t.verification.packs.model.result import Status
from c5t.verification.packs.model.runner import Context
from c5t.verification.packs.model.tests.conftest import fake_context, missing_context

RC = {"model": "rc", "solver": {"t_end": 5.0}, "output": "v_c"}
RC_REF = {"name": "rc_step_charge", "abs_tol": 1e-6}
MSD = {"model": "msd", "solver": {"t_end": 3.0}, "output": "x"}
MSD_REF = {"name": "msd_free_underdamped", "abs_tol": 1e-6}


def _mutant_context() -> Context:
    """FX-RC mutant: tau = R / C instead of R C."""
    good = PYTHON_MODELS["rc"]
    mutant = replace(good, rhs=lambda _t, y, p: (p["V"] - y) / (p["R"] / p["C"]))
    return Context({"rc": mutant}, MODELICA_MODELS)


@pytest.mark.parametrize(
    ("first", "tight", "status"),
    [
        (True, True, Status.PASS),
        (False, False, Status.FAIL),
        (True, False, Status.INDETERMINATE),
        (False, True, Status.INDETERMINATE),
    ],
)
def test_decide(first: bool, tight: bool, status: Status) -> None:
    assert decide(first, tight)[0] is status


@pytest.mark.parametrize(("case", "ref"), [(RC, RC_REF), (MSD, MSD_REF)])
def test_python_path_passes_against_reference(case: dict, ref: dict) -> None:
    result = check_reference(case | {"path": "python", "reference": ref})
    assert result.status is Status.PASS, result.reason
    assert result.value is not None and result.value < 1e-6
    assert result.unit in {"V", "m"}
    assert "tightened_comparison" in result.evidence


def test_mutant_fails() -> None:
    data = RC | {"path": "python", "reference": RC_REF}
    result = check_reference(data, _mutant_context())
    assert result.status is Status.FAIL
    assert result.value > 0.1


def test_no_reference_is_indeterminate() -> None:
    result = check_reference(RC | {"path": "python"})
    assert result.status is Status.INDETERMINATE
    assert "evidence only" in result.reason
    assert result.evidence["run"]["meta"]["model_hash"].startswith("sha256:")


def test_loose_solver_that_flips_the_verdict_is_indeterminate() -> None:
    """Tolerance set between the loose and the tightened error: the verdict flips."""
    loose = {"t_end": 3.0, "rtol": 1e-3, "atol": 1e-3, "method": "RK23", "n_points": 301}
    probe_ref = {"name": "msd_free_underdamped", "abs_tol": 1e-12}
    probe = check_reference(MSD | {"path": "python", "solver": loose, "reference": probe_ref})
    coarse = probe.evidence["comparison"]["max_abs_error"]
    fine = probe.evidence["tightened_comparison"]["max_abs_error"]
    assert fine < coarse
    between = {"name": "msd_free_underdamped", "abs_tol": (coarse * fine) ** 0.5}
    result = check_reference(MSD | {"path": "python", "solver": loose, "reference": between})
    assert result.status is Status.INDETERMINATE
    assert "tightened" in result.reason


@pytest.mark.parametrize(("case", "ref"), [(RC, RC_REF), (MSD, MSD_REF)])
def test_modelica_path_with_fake_session(case: dict, ref: dict) -> None:
    result = check_reference(case | {"path": "modelica", "reference": ref}, fake_context())
    assert result.status is Status.PASS, result.reason
    assert result.evidence["run"]["meta"]["tool"] == "OpenModelica"


@pytest.mark.parametrize(("optional", "status"), [(True, Status.SKIPPED), (False, Status.FAIL)])
def test_missing_openmodelica(optional: bool, status: Status) -> None:
    data = RC | {"path": "modelica", "reference": RC_REF, "optional": optional}
    result = check_reference(data, missing_context())
    assert result.status is status
    assert "tool missing" in result.reason


@pytest.mark.parametrize(
    "bad",
    [
        {"path": "simulink"},
        {"model": "nope"},
        {"params": {"Rx": 1}},
        {"solver": {}},
        {"reference": {"name": "msd_free_underdamped", "abs_tol": 1e-6}},
        {"reference": {"name": "rc_step_charge"}},
        {"output": "i"},
    ],
)
def test_bad_input_fails_with_reason(bad: dict) -> None:
    data = RC | {"path": "python", "reference": RC_REF} | bad
    result = check_reference(data)
    assert result.status is Status.FAIL
    assert result.reason.startswith(("bad input", "model did not run"))


def test_paths_agree_with_reference_passes() -> None:
    data = MSD | {"agree": {"abs_tol": 1e-4}, "reference": MSD_REF | {"abs_tol": 1e-4}}
    result = check_paths_agree(data, fake_context())
    assert result.status is Status.PASS, result.reason
    assert [r["meta"]["path"] for r in result.evidence["runs"]] == ["python", "modelica"]


def test_paths_agree_without_reference_is_indeterminate() -> None:
    result = check_paths_agree(RC | {"agree": {"abs_tol": 1e-4}}, fake_context())
    assert result.status is Status.INDETERMINATE


def test_paths_disagree_fails() -> None:
    result = check_paths_agree(RC | {"agree": {"abs_tol": 1e-4}}, fake_context(scale=1.05))
    assert result.status is Status.FAIL
    assert "disagree" in result.reason


def test_paths_agree_with_changed_params_passes() -> None:
    data = RC | {"agree": {"abs_tol": 1e-4}, "params": {"V": 2.0}, "reference": RC_REF}
    good = check_paths_agree(data, fake_context())
    assert good.status is Status.PASS


def test_paths_agree_missing_tool() -> None:
    data = RC | {"agree": {"abs_tol": 1e-4}, "optional": True}
    assert check_paths_agree(data, missing_context()).status is Status.SKIPPED


def test_every_result_is_plain_json() -> None:
    for data in (RC | {"path": "python", "reference": RC_REF}, RC | {"path": "nope"}):
        text = json.dumps(check_reference(data).to_dict(), allow_nan=False)
        assert set(json.loads(text)) == {"value", "unit", "status", "evidence", "reason"}


def test_registry_names() -> None:
    assert set(CHECKS) == {"model.reference", "model.paths_agree"}
