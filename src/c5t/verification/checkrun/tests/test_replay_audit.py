"""Check replay score units, leakage rejection and missing comparison handling."""

import pytest

from c5t.verification.checkrun.replay_audit import _comparison, _folds


def test_offline_comparison():
    folds = [
        dict(
            fit_start=0,
            fit_stop=i,
            validation_start=i,
            score_start=i + 20,
            validation_stop=i + 100,
            rmse=0.005,
        )
        for i in (300, 400, 500)
    ]
    r = dict(protocol="range-v2.2-emps", n_init=20, samples=600, folds=folds)
    scores = _folds(r, "emps")
    row = _comparison("run", "emps", "test", 6, scores, {})
    assert row["fold_errors"] == [-1] * 3
    assert row["historical"] is None
    folds[1]["fit_stop"] = 401
    with pytest.raises(ValueError):
        _folds(r, "emps")
