"""optimization.cma: CMA-ES finds zeta = 0.690 on FX-2ND, and the FX-2ND mutants fail."""

from __future__ import annotations

import pytest

from c5t.verification.packs.optimization import check_cma as module
from c5t.verification.packs.optimization.check_cma import check_cma
from c5t.verification.packs.optimization.cma_search import CmaOptions
from c5t.verification.packs.optimization.result import ModelRunError, Status, ToolMissingError


@pytest.fixture(scope="module")
def default_result():
    return check_cma({})


def test_finds_zeta_for_five_percent(default_result):
    r = default_result
    assert r.status is Status.PASS, r.reason
    assert round(r.value, 3) == 0.690
    assert r.unit == "1"
    assert r.value == pytest.approx(r.evidence["exact"][0], abs=1e-6)
    assert r.evidence["cma"]["converged"] and r.evidence["cma_tightened"]["converged"]


def test_evidence_has_what_the_receipt_needs(default_result):
    e = default_result.evidence
    assert e["input_hash"].startswith("sha256:")
    assert {t["name"] for t in e["tools"]} == {"cma", "scipy"}
    assert all(t["version"] and t["licence"] != "unknown" for t in e["tools"])
    assert e["cma_options"]["seed"] == 1
    assert e["solver"]["method"] == "DOP853"
    assert e["param_units"] == {"overshoot": "1", "w_n": "rad/s"}
    assert set(e["determinism"]["env"]) == {
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "PYTHONHASHSEED",
    }


def test_same_seed_same_bits(default_result):
    again = check_cma({})
    assert again.to_dict() == default_result.to_dict()


def test_other_seed_same_answer():
    r = check_cma({"cma": {"seed": 7, "x0": [0.2], "sigma0": 0.3}})
    assert r.status is Status.PASS, r.reason
    assert round(r.value, 3) == 0.690


def test_correct_claim_passes():
    r = check_cma({"claim": {"value": 0.690}})
    assert r.status is Status.PASS, r.reason


def test_mutant_zeta_0_3_accepted_for_five_percent_fails():
    r = check_cma({"claim": {"value": 0.3}})
    assert r.status is Status.FAIL
    assert "claim" in r.reason


def test_mutant_loosened_requirement_fails():
    r = check_cma({"params": {"overshoot": 0.10}, "claim": {"value": 0.690}})
    assert r.status is Status.FAIL


def test_loosened_requirement_alone_finds_its_own_answer():
    r = check_cma({"params": {"overshoot": 0.10}})
    assert r.status is Status.PASS, r.reason
    assert r.value == pytest.approx(0.5912, abs=1e-4)


def test_mutant_wrong_model_in_objective_fails(mutant_problems):
    r = check_cma({}, problems=mutant_problems)
    assert r.status is Status.FAIL, r.reason
    assert r.value == pytest.approx(0.690107 / 1.5, abs=1e-5)


def test_no_exact_answer_is_indeterminate(mutant_problems):
    r = check_cma({"problem": "no_exact"}, problems=mutant_problems)
    assert r.status is Status.INDETERMINATE


def test_verdict_changing_when_tightened_is_indeterminate(mutant_problems):
    r = check_cma({"problem": "unstable", "agree": {"abs_tol": 1e-4}}, problems=mutant_problems)
    assert r.status is Status.INDETERMINATE
    assert "tightened" in r.reason


def test_too_few_evaluations_is_indeterminate():
    r = check_cma({"cma": {"max_evals": 8}})
    assert r.status is Status.INDETERMINATE
    assert "did not reach" in r.reason


@pytest.mark.parametrize(
    "data",
    [
        {"problem": "nope"},
        {"params": {"zeta": 0.5}},
        {"cma": {"popsize": 4}},
        {"cma": {"seed": 0}},
        {"cma": {"x0": [0.5, 0.5]}},
        {"solver": {"rtol": -1}},
        {"agree": {"abs_tol": 0, "rel_tol": 0}},
        {"claim": {"value": [0.6, 0.7]}},
        {"params": {"overshoot": 1.5}},
    ],
)
def test_bad_input_fails(data):
    r = check_cma(data)
    assert r.status is Status.FAIL
    assert r.reason.startswith("bad input")


def _missing(_name):
    raise ToolMissingError("cma is not installed")


def test_missing_tool_skipped_only_when_optional(monkeypatch):
    monkeypatch.setattr(module, "tool", _missing)
    assert check_cma({"optional": True}).status is Status.SKIPPED
    assert check_cma({}).status is Status.FAIL


def test_simulation_failure_is_indeterminate(monkeypatch):
    def boom(*_args):
        raise ModelRunError("integration failed")

    monkeypatch.setattr(module, "run_cma", boom)
    assert check_cma({}).status is Status.INDETERMINATE


def test_options_parse():
    opts = CmaOptions.from_dict({"x0": [0.3], "sigma0": 0.1})
    assert opts.x0 == (0.3,) and opts.sigma0 == 0.1
