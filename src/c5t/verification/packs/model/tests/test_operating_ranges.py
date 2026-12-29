"""Prove unseen regimes are preferred and spurious local terms lose on fresh blocks."""

import numpy as np
import pytest

from c5t.verification.packs.model.operating_ranges import representative
from c5t.verification.packs.model.tournament import Candidate, tournament


@pytest.mark.parametrize("task", ["emps", "tanks", "silverbox"])
def test_range(task):
    y = np.zeros(600)
    y[375:400] = 2
    rows = representative(task, y, y, 0.1, 20)
    fold, stats = rows[0]
    assert fold.fit_stop == 300 and fold.validation_stop == 400
    assert stats["new_range"]
    assert not rows[1][1]["new_range"]
    for f, _ in rows:
        assert f.fit_stop <= f.validation_start < f.score_start < f.validation_stop


def test_local_term():
    u = np.linspace(0.1, 2, 600)

    def sim(params, d):
        return np.arange(len(d.u)) * d.dt, params["a"] * d.u + params.get("b", 0) * d.u**3

    a = Candidate("linear", "a*u", {"a": 1.1}, sim)
    b = Candidate("extra", "a*u+b*u^3", {"a": 1.1, "b": 0.1}, sim)
    for y, want in [(u + 0.2 * u**3, b), (u + 0.2 * u**3 * (u < 0.9), a)]:
        winner, r = tournament(a, b, u, y, 0.1, 20, scale=0.01, lam=0.01, budget=200, task="emps")
        assert winner == want
        assert r["candidates"][0]["protocol"] == "range-v2.2-emps"
