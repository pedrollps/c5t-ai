"""The MultiDomain notebooks' mass-spring-damper (Okello, MIT) run by the model pack.

01 Mechanical uses m = 10 kg, b = 8 N s/m, k = 100 N/m and prints poles -0.4 +- 3.13687743j.
The model pack's msd model with those numbers, released from 1 m, must follow the textbook
free response, and its oscillation and decay must match those poles.
"""

import numpy as np
import pytest

from c5t.verification.packs.model.library.msd import MODEL
from c5t.verification.packs.model.python_path import run_python
from c5t.verification.packs.model.reference import _msd_free_underdamped
from c5t.verification.packs.model.solver import SolverSettings

PARAMS = {"m": 10.0, "d": 8.0, "k": 100.0, "x0": 1.0}


def test_notebook_msd_follows_the_closed_form() -> None:
    result = run_python(MODEL, PARAMS, SolverSettings(t_end=12.0, n_points=2401))
    t = np.linspace(0.0, 12.0, 2401)
    exact = _msd_free_underdamped(t, PARAMS)["x"]
    assert np.max(np.abs(result.series["x"] - exact)) < 1e-6


def test_its_peaks_match_the_notebook_poles() -> None:
    result = run_python(MODEL, PARAMS, SolverSettings(t_end=12.0, n_points=24001))
    x, t = result.series["x"], np.linspace(0.0, 12.0, 24001)
    peaks = [i for i in range(1, len(x) - 1) if x[i - 1] < x[i] > x[i + 1]]
    period = np.mean(np.diff(t[peaks]))
    assert 2 * np.pi / period == pytest.approx(3.13687743, rel=1e-3)  # damped frequency
    decay = np.log(x[peaks[0]] / x[peaks[1]]) / (t[peaks[1]] - t[peaks[0]])
    assert decay == pytest.approx(0.4, rel=1e-3)  # minus the real part of the poles
