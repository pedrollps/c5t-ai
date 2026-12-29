"""FX-DCM: reference, locked units, energy balance and STL requirements, with the mutants."""

from __future__ import annotations

import builtins
import json

import numpy as np
import pytest

from c5t.verification.packs.model.cli import main
from c5t.verification.packs.model.energy import check_energy
from c5t.verification.packs.model.registry import CHECKS
from c5t.verification.packs.model.stl import Requirement, check_requirements, direct, parse
from c5t.verification.packs.model.units_check import check_units

K = 0.0105 * 60 / (2 * np.pi)
LOCKED = {
    "R": [1, "ohm"],
    "L": [500, "mH"],
    "k_e": [0.0105, "V/rpm"],
    "k_t": [K, "N*m/A"],
    "J": [0.01, "kg*m^2"],
    "b": [0.1, "N*m*s/rad"],
    "V": [12, "V"],
    "tau_load": [0, "N*m"],
}
SOLVER = {"t_end": 5, "n_points": 2001, "rtol": 1e-9, "atol": 1e-11}
TERMS = {"in": ["p_in"], "out": ["p_r", "p_b", "p_load"], "stored": ["e_store"]}
REQS = [
    {"name": "current_limit", "output": "i", "op": "<=", "bound": 11.5, "state": "LOCKED"},
    {
        "name": "reaches_speed",
        "output": "w",
        "kind": "eventually",
        "op": ">=",
        "bound": 10,
        "window": [0, 2],
        "state": "LOCKED",
    },
    {"name": "speed_cap", "output": "w", "op": "<=", "bound": 11, "state": "DRAFT"},
]


def ref_input(model: str, output: str = "w") -> dict:
    return {
        "path": "python",
        "model": model,
        "solver": SOLVER,
        "output": output,
        "reference": {"name": "dcm_step", "abs_tol": 1e-6, "rel_tol": 1e-6, "params": LOCKED},
    }


def test_dcm_matches_reference():
    for output in ("i", "w"):
        res = CHECKS["model.reference"](ref_input("dcm", output), None)
        assert res.status == "PASS", res.reason
        assert "locked parameters" in res.evidence["reference"]["statement"]


def test_ke_in_rpm_mutant_fails_reference():
    res = CHECKS["model.reference"](ref_input("dcm_ke_rpm"), None)
    assert res.status == "FAIL"


def test_units_pass_and_name_the_mutant():
    good = check_units({"model": "dcm", "solver": SOLVER, "locked": LOCKED})
    assert good.status == "PASS" and good.evidence["reference"]
    bad = check_units({"model": "dcm_ke_rpm", "solver": SOLVER, "locked": LOCKED})
    assert bad.status == "FAIL" and "k_e" in bad.reason
    assert bad.evidence["wrong"]["k_e"]["ratio"] == pytest.approx(2 * np.pi / 60)


def test_units_unlocked_and_wrong_dimension():
    partial = {k: v for k, v in LOCKED.items() if k != "b"}
    res = check_units({"model": "dcm", "solver": SOLVER, "locked": partial})
    assert res.status == "INDETERMINATE" and "b" in res.reason
    wrong = LOCKED | {"k_e": [0.0105, "N*m"]}
    res = check_units({"model": "dcm", "solver": SOLVER, "locked": wrong})
    assert res.status == "FAIL" and "cannot convert" in res.reason
    res = check_units({"model": "dcm", "solver": SOLVER, "locked": LOCKED | {"x": 1}})
    assert res.status == "FAIL" and "not a model parameter" in res.reason


def test_units_without_pint(monkeypatch):
    import c5t.verification.packs.model.locked as locked

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "pint":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(locked, "_REGISTRY", None)
    monkeypatch.setattr(builtins, "__import__", fake)
    data = {"model": "dcm", "solver": SOLVER, "locked": LOCKED, "optional": True}
    assert check_units(data).status == "SKIPPED"
    assert check_units(data | {"optional": False}).status == "FAIL"


def test_energy_balance():
    data = {"model": "dcm", "solver": SOLVER, "terms": TERMS, "rel_tol": 1e-4}
    good = check_energy(data)
    assert good.status == "PASS" and good.value < 1e-5
    for mutant in ("dcm_kt_ke", "dcm_ke_rpm"):
        bad = check_energy(data | {"model": mutant})
        assert bad.status == "FAIL" and "does not balance" in bad.reason


def test_energy_needs_a_tolerance_and_terms():
    res = check_energy({"model": "dcm", "solver": SOLVER, "terms": TERMS})
    assert res.status == "INDETERMINATE"
    res = check_energy(
        {
            "model": "dcm",
            "solver": SOLVER,
            "terms": {"in": ["p_x"], "out": [], "stored": []},
            "rel_tol": 1,
        }
    )
    assert res.status == "FAIL"


def test_energy_balance_on_rc_with_its_own_terms():
    res = check_energy(
        {
            "model": "rc",
            "solver": {"t_end": 1},
            "rel_tol": 1e-3,
            "terms": {"in": ["v_c"], "out": [], "stored": []},
        }
    )
    assert res.status == "FAIL"


def test_direct_reading():
    t = np.array([0.0, 1.0, 2.0, 3.0])
    x = np.array([0.0, 2.0, 1.0, 0.5])
    req = Requirement("r", "x", "always", "<=", 1.5, (0.5, 2.5), "LOCKED")
    margin, at = direct(req, t, x)
    assert margin == pytest.approx(-0.5) and at == 1.0
    ev = Requirement("r", "x", "eventually", ">=", 1.5, None, "LOCKED")
    assert direct(ev, t, x) == (pytest.approx(0.5), 1.0)


def test_requirement_parsing():
    assert parse(REQS[1]).text(5.0) == "out = eventually[0.0,2.0](x >= 10.0)"
    assert (
        parse({"name": "n", "output": "i", "op": "<=", "bound": 1e-5})
        .text(1.0)
        .endswith("(x <= 0.00001)")
    )
    with pytest.raises(ValueError):
        parse({"name": "n", "output": "i", "op": "<", "bound": 1})


def stl_input(model: str, reqs=REQS) -> dict:
    return {"model": model, "solver": SOLVER, "requirements": reqs}


def test_requirements_need_rtamt(monkeypatch):
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "rtamt":
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    assert check_requirements(stl_input("dcm") | {"optional": True}).status == "SKIPPED"
    res = check_requirements(stl_input("dcm"))
    assert res.status == "FAIL" and "rtamt" in res.reason


def test_requirements_bad_input():
    res = check_requirements(stl_input("dcm", [{"name": "x", "output": "w", "op": "~"}]))
    assert res.status == "FAIL"


class TestWithRtamt:
    @pytest.fixture(autouse=True)
    def _rtamt(self):
        pytest.importorskip("rtamt")

    def test_dcm_meets_locked_requirements(self):
        res = check_requirements(stl_input("dcm"))
        assert res.status == "PASS", res.reason
        rows = {r["name"]: r for r in res.evidence["requirements"]}
        assert all(r["agree"] for r in rows.values())
        assert rows["current_limit"]["robustness"] == pytest.approx(11.5 - 10.9036, abs=1e-3)

    def test_mutant_breaks_current_limit(self):
        res = check_requirements(stl_input("dcm_ke_rpm"))
        assert res.status == "FAIL" and "current_limit" in res.reason
        assert "worst" in res.reason

    def test_draft_only_is_measured_not_judged(self):
        res = check_requirements(stl_input("dcm_kt_ke", [REQS[2]]))
        assert res.status == "INDETERMINATE" and res.evidence["requirements"][0]["holds"] is False

    def test_draft_violation_does_not_fail(self):
        res = check_requirements(stl_input("dcm_kt_ke", [REQS[1], REQS[2]]))
        assert res.status == "PASS"


def test_cli_runs_new_checks(tmp_path, capsys):
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"model": "dcm", "solver": SOLVER, "locked": LOCKED}))
    assert main(["model.units", "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


def test_second_energy_run_uses_a_finer_grid() -> None:
    from c5t.verification.packs.model.energy import _finer, integrate
    from c5t.verification.packs.model.solver import SolverSettings

    fine = _finer(SolverSettings(t_end=2.0, n_points=21, rtol=1e-6))
    assert fine.n_points == 81 and fine.rtol < 1e-6
    # power that jumps at t = 1 (a force switched off): the coarse grid's trapezoid is off by
    # half a step of the jump, the finer grid by a quarter of that, so the two runs disagree
    exact = 1.0
    errors = []
    for n in (21, fine.n_points):
        t = np.linspace(0.0, 2.0, n)
        errors.append(abs(integrate(t, np.where(t < 1.0 - 1e-12, 1.0, 0.0)) - exact))
    assert errors[1] < errors[0] / 3


def test_bad_balance_inputs_fail_closed():
    data = {"model": "dcm", "solver": SOLVER, "terms": TERMS, "rel_tol": 1e-4}
    for tol in (True, float("inf"), -1, "bad"):
        assert check_energy(data | {"rel_tol": tol}).status == "FAIL"
    for terms in ({"in": []}, {"in": "p"}, {"in": ["p"], "out": ["p"]}):
        assert check_energy(data | {"terms": TERMS | terms}).status == "FAIL"


def test_invalid_solver_and_tolerance():
    from c5t.verification.packs.model.compare import Tolerance
    from c5t.verification.packs.model.solver import SolverSettings

    for opts in ({"max_step": -1}, {"rtol": np.inf}, {"n_points": 4.5}):
        with pytest.raises(ValueError):
            SolverSettings(1, **opts)
    with pytest.raises(ValueError):
        Tolerance(abs_tol=np.inf)


def test_windows_and_locked_verdict():
    from c5t.verification.packs.model.stl import _verdict

    base = dict(name="x", output="x", bound=1, op="<=")
    for window in ([], [1], [1, 0], [-1, 1], [0, np.nan]):
        with pytest.raises(ValueError):
            parse(base | {"window": window})
    with pytest.raises(ValueError):
        direct(parse(base | {"window": [0, 2]}), np.arange(2), np.arange(2))
    locked = dict(name="x", state="LOCKED", agree=True, holds=False, robustness=-1, worst_at=0)
    rows = [locked, locked | {"state": "DRAFT", "agree": False}]
    assert _verdict(rows, rows)[0] == "FAIL"
