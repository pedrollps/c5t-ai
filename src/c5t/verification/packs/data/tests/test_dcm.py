"""Closed-form DC motor against an independent RK4 integration."""

from __future__ import annotations

import numpy as np
import pytest

from c5t.verification.packs.data import dcm
from c5t.verification.packs.data.fixture import PARAMS
from c5t.verification.packs.data.result import InputError


def _rk4(p: dcm.MotorParams, t_end: float, dt: float) -> tuple[np.ndarray, np.ndarray]:
    def f(x: np.ndarray) -> np.ndarray:
        i, w = x
        return np.array([(p.V - p.R * i - p.k_e * w) / p.L, (p.k_t * i - p.b * w - p.T_load) / p.J])

    steps = round(t_end / dt)
    x, out = np.zeros(2), [np.zeros(2)]
    for _ in range(steps):
        k1 = f(x)
        k2 = f(x + dt / 2 * k1)
        k3 = f(x + dt / 2 * k2)
        k4 = f(x + dt * k3)
        x = x + dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        out.append(x)
    return np.arange(steps + 1) * dt, np.array(out)


def test_matches_rk4() -> None:
    p = dcm.MotorParams.from_mapping(PARAMS | {"t_step": 0.0})
    times, ref = _rk4(p, 0.3, 1e-5)
    got = dcm.step_response(p, times)
    assert np.max(np.abs(got["i"] - ref[:, 0])) < 1e-6
    assert np.max(np.abs(got["omega"] - ref[:, 1])) < 1e-6


def test_steady_state_and_rest_before_step() -> None:
    p = dcm.MotorParams.from_mapping(PARAMS)
    i_ss, w_ss = dcm.steady_state(p)
    assert w_ss == pytest.approx(0.6 / 0.00252)
    out = dcm.step_response(p, np.array([0.0, 0.049, 5.0]))
    assert out["omega"][:2].tolist() == [0.0, 0.0]
    assert out["omega"][2] == pytest.approx(w_ss, rel=1e-9)
    assert out["i"][2] == pytest.approx(i_ss, rel=1e-9)


def test_load_torque_lowers_speed() -> None:
    p = dcm.MotorParams.from_mapping(PARAMS | {"T_load": 0.01})
    _, w_ss = dcm.steady_state(p)
    out = dcm.step_response(p, np.array([5.0]))
    assert out["omega"][0] == pytest.approx(w_ss, rel=1e-9)
    assert w_ss < 0.6 / 0.00252


def test_repeated_eigenvalue_branch() -> None:
    a = np.array([[-1.0, 1.0], [0.0, -1.0]])
    t = np.array([0.0, 0.5, 2.0])
    got = dcm._expm2(a, t)
    for k, tk in enumerate(t):
        assert np.allclose(got[k], np.exp(-tk) * np.array([[1.0, tk], [0.0, 1.0]]))


@pytest.mark.parametrize(
    "bad",
    [
        {"R": 0.0},
        {"L": -1.0},
        {"J": float("nan")},
        {"V": "12"},
        {"extra": 1.0},
        {"V": True},
    ],
)
def test_bad_params(bad: dict) -> None:
    with pytest.raises(InputError):
        dcm.MotorParams.from_mapping(PARAMS | bad)


def test_missing_param() -> None:
    raw = dict(PARAMS)
    del raw["R"]
    with pytest.raises(InputError, match="R is missing"):
        dcm.MotorParams.from_mapping(raw)


def test_no_steady_state() -> None:
    p = dcm.MotorParams.from_mapping(PARAMS | {"b": 0.0, "k_t": 0.0, "k_e": 0.0})
    with pytest.raises(InputError, match="steady state"):
        dcm.step_response(p, np.array([1.0]))
