"""Catch cut-short or corrupt solver output before interpolation can hide it."""

from __future__ import annotations

import numpy as np
import pytest

from c5t.verification.packs.model.checks import check_reference
from c5t.verification.packs.model.library import MODELICA_MODELS, PYTHON_MODELS
from c5t.verification.packs.model.resample import resample
from c5t.verification.packs.model.result import Status
from c5t.verification.packs.model.runner import Context
from c5t.verification.packs.model.tests.conftest import FakeSession


@pytest.mark.parametrize(
    "times", [[0, 0.99999], [0.001, 1], [0, 1, 0.5, 1], [0, np.nan, 1], [0], [], [0, 0]]
)
def test_invalid_native_timeline(times):
    with pytest.raises(ValueError):
        resample(np.array(times), np.ones(len(times)), np.linspace(0, 1, 10))


def test_nonfinite_event_value_is_not_discarded():
    with pytest.raises(ValueError, match="non-finite"):
        resample(np.array([0, 0, 1]), np.array([np.nan, 1, 2]), np.array([0, 1]))


def test_roundoff_at_endpoint_is_accepted():
    times = np.array([0.0, np.nextafter(1.0, 0.0)])
    assert resample(times, np.ones(2), np.array([0.0, 1.0])).tolist() == [1.0, 1.0]


def test_judge_rejects_short_simulation_even_at_generous_tolerance():
    class Truncated(FakeSession):
        def solutions(self, names):
            return super().solutions(names)[:, :-1]

    ctx = Context(PYTHON_MODELS, MODELICA_MODELS, Truncated)
    request = {
        "path": "modelica",
        "model": "rc",
        "solver": {"t_end": 1.0, "n_points": 101},
        "output": "v_c",
        "reference": {"name": "rc_step_charge", "abs_tol": 1.0},
    }
    verdict = check_reference(request, ctx)
    assert verdict.status == Status.FAIL
    assert "incomplete trajectory" in verdict.reason
