"""Test conservation, archived EMPS score replay, selection boundaries and actual refits."""

from statistics import mean
from types import SimpleNamespace

import numpy as np
import pytest

from c5t.verification.packs.model.conservation import crosscheck, instrument
from c5t.verification.packs.model.parsimony import choose
from c5t.verification.packs.model.tournament import Candidate, tournament


def test_energy():
    assert "der(workIn)" in instrument("model EnergyCheck\nend EnergyCheck;")
    one = np.ones(10)
    series = {
        "P_drive": one,
        "P_damper": one,
        "P_qdamper": one * 0,
        "E_kin": one,
        "E_spring": one,
        "workIn": np.arange(10.0),
        "workOut": np.arange(10.0),
    }
    run = SimpleNamespace(time=np.arange(10.0), output=series.__getitem__)
    assert crosscheck(run)["consistent"]
    series["workOut"] *= 0.998
    assert not crosscheck(run)["consistent"]


def test_archived_scores():
    small = {"name": "friction", "parameters": 6, "mean_rmse": mean([9.04, 6.67])}
    big = {"name": "position", "parameters": 8, "mean_rmse": mean([5.85, 5.18])}
    assert choose(small, big)["kept"] == "position"
    small["mean_rmse"] = 100
    for score, expected in ((95, "position"), (95.001, "friction")):
        big["mean_rmse"] = score
        assert choose(big, small)["kept"] == expected


def test_tournament():
    u = np.linspace(0.1, 2, 120)

    def linear(p, d):
        return np.arange(len(d.u)) * d.dt, p["a"] * d.u

    def cubic(p, d):
        t, y = linear(p, d)
        return t, y + p["b"] * d.u**3

    a = Candidate("linear", "a*u", {"a": 1.2}, linear)
    b = Candidate("cubic", "a*u+b*u^3", {"a": 1.2, "b": 0.4}, cubic)
    kw = {"scale": 0.01, "lam": 0.01, "budget": 200}
    for y, expected in ((u, a), (u + 0.5 * u**3, b)):
        winner, r = tournament(a, b, u, y, 0.1, 2, **kw)
        assert winner is expected
        assert all(len(c["fits"]) == 3 for c in r["candidates"])
        assert abs(r["final_fit"]["values"]["a"] - 1) < 0.01
    with pytest.raises(ValueError):
        tournament(a, a, u, u, 0.1, 2, **kw)


@pytest.mark.parametrize("drift,expected", [(0, "PASS"), (0.002, "FAIL")])
def test_work_judge(monkeypatch, drift, expected):
    from c5t.verification.packs.model import energy

    def run(req, settings, ctx):
        t = settings.grid
        series = dict(
            power=t * 0 + 1, loss=t * 0 + 1, stored=t * 0, workIn=t, workOut=t * (1 - drift)
        )
        return SimpleNamespace(time=t, output=series.__getitem__)

    monkeypatch.setattr(energy, "execute", run)
    monkeypatch.setattr(energy, "summary", lambda *args: {})
    req = dict(
        model="example",
        solver=dict(t_end=1, n_points=10),
        rel_tol=0.001,
        terms={"in": ["power"], "out": ["loss"], "stored": ["stored"]},
        integrated_work=True,
    )
    receipt = energy.check_energy(req).to_dict()
    assert receipt["status"] == expected
    assert len(receipt["evidence"]["work_checks"]) == 2


def test_independent_records():
    def simulate(p, d):
        return np.arange(len(d.u)) * d.dt, d.y0 + p["k"] * (d.u - d.u[0]) + p.get("offset", 0)

    a = Candidate("a", "gain", {"k": 1.0}, simulate)
    b = Candidate("b", "gain plus offset", {"k": 1.0, "offset": 0.1}, simulate)
    x = (np.arange(90.0), np.arange(75.0) * 2)
    y = (x[0] + 3, x[1] - 100)
    winner, row = tournament(a, b, x, y, 0.01, 2, scale=1.0, lam=0.1, budget=12, task="ced")
    assert winner is a
    assert row["candidates"][0]["mean_rmse"] == 0
    assert len(row["candidates"][0]["records"]) == 2


def test_signed_step_and_budget():
    from c5t.verification.packs.model.tournament import fit

    calls = []

    def sim(p, d):
        calls.append(p["b"])
        return np.arange(len(d.u)) * d.dt, p["b"] * d.u

    c = Candidate("signed", "b*u", {"b": 0.0}, sim, {"b": 10.0})
    u = np.ones(80)
    for budget in (2, 20):
        calls.clear()
        fit_result = fit(c, u, -3 * u, 1.0, 2, 1.0, 0.01, budget)
        assert len(calls) == fit_result["evaluations"] <= budget
        assert fit_result["converged"] == (budget == 20)
        if budget == 20:
            assert fit_result["values"]["b"] == pytest.approx(-3 / 1.0001)
