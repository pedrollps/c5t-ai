"""Kalman parity: an independent textbook filter must match the filterpy reference."""

from __future__ import annotations

import json
import os
import sys

import numpy as np
import pytest

from c5t.core.process import run_tool
from c5t.verification.packs.common import Status
from c5t.verification.packs.control import KALMAN_CHECK_ID, check_kalman_parity

# Constant-velocity model, position measured.
F = [[1.0, 1.0], [0.0, 1.0]]
H = [[1.0, 0.0]]
Q = [[0.01, 0.0], [0.0, 0.01]]
R = [[0.5]]
X0 = [0.0, 0.0]
P0 = [[1.0, 0.0], [0.0, 1.0]]
ZS = [[1.0], [2.1], [2.9], [4.2]]
TOLS = {"rtol": 1e-9, "atol": 1e-12}
EXTRA = {"symmetry_tol": 1e-12, "psd_tol": 1e-12, "alpha": 1e-6, "min_steps": 4}


def textbook(zs: list[list[float]] = ZS) -> tuple[list, list, list]:
    """Standard-form KF (``P = (I - K H) P``), written independently of filterpy."""
    f, h, q, r = (np.array(m) for m in (F, H, Q, R))
    x, p = np.array(X0), np.array(P0)
    xs, ps, nis = [], [], []
    for z in zs:
        x, p = f @ x, f @ p @ f.T + q
        y = np.array(z) - h @ x
        s = h @ p @ h.T + r
        k = p @ h.T @ np.linalg.inv(s)
        x, p = x + k @ y, (np.eye(2) - k @ h) @ p
        xs.append(x.tolist())
        ps.append(p.tolist())
        nis.append(float(y @ np.linalg.inv(s) @ y))
    return xs, ps, nis


def run(**overrides: object):
    xs, ps, nis = textbook()
    kwargs = {
        "f": F,
        "h": H,
        "q": Q,
        "r": R,
        "x0": X0,
        "p0": P0,
        "measurements": ZS,
        "x_post": xs,
        "p_post": ps,
        "nis": nis,
        **TOLS,
        **EXTRA,
    }
    kwargs.update(overrides)
    return check_kalman_parity(**kwargs)


def test_independent_filter_passes() -> None:
    result = run()
    assert result.status is Status.PASS
    assert result.check == KALMAN_CHECK_ID
    assert result.value is not None and result.value < 1e-12


def test_evidence_shape() -> None:
    evidence = run().evidence
    assert evidence is not None
    assert evidence["dim_x"] == 2 and evidence["dim_z"] == 1 and evidence["steps"] == 4
    assert evidence["tolerance"] == {**TOLS, "symmetry_tol": 1e-12, "psd_tol": 1e-12}
    nis_test = evidence["nis_test"]
    assert (nis_test["steps"], nis_test["dim_z"], nis_test["dof"]) == (4, 1, 4)
    assert nis_test["lower"] < nis_test["mean_nis"] < nis_test["upper"]
    assert set(evidence["residuals"]) == {"x_post", "p_post", "nis"}
    assert len(evidence["reference_nis"]) == 4
    assert evidence["claimed_min_eigenvalue"] > 0
    json.loads(run().to_json())


def test_state_mismatch_fails_with_the_residual() -> None:
    xs, _, _ = textbook()
    xs[2][0] += 1e-3
    result = run(x_post=xs)
    assert result.status is Status.FAIL
    worst = result.evidence["residuals"]["x_post"]
    assert worst["index"] == [2, 0]
    assert worst["abs_residual"] == pytest.approx(1e-3)
    assert "x_post" in result.reason


def test_nis_mismatch_fails() -> None:
    _, _, nis = textbook()
    nis[0] *= 2
    result = run(nis=nis)
    assert result.status is Status.FAIL
    assert not result.evidence["residuals"]["nis"]["ok"]


def test_nis_outside_chi_square_interval_fails() -> None:
    # Claimed NIS equal to a (wrongly) scaled reference would fail parity first, so
    # loosen parity: only the chi-square interval can reject a huge average NIS.
    result = run(nis=[1e3] * 4, rtol=1e9, atol=1e9)
    assert result.status is Status.FAIL
    assert "chi-square interval" in result.reason


def test_too_few_steps_is_indeterminate() -> None:
    result = run(min_steps=5)
    assert result.status is Status.INDETERMINATE
    assert "too few measurements" in result.reason


def test_mismatch_within_tolerance_passes() -> None:
    xs, _, _ = textbook()
    xs[0][0] += 1e-6
    assert run(x_post=xs, rtol=0, atol=1e-5).status is Status.PASS


def test_asymmetric_covariance_fails() -> None:
    _, ps, _ = textbook()
    ps[1][0][1] += 0.1
    result = run(p_post=ps)
    assert result.status is Status.FAIL
    assert "step 1 is not symmetric" in result.reason


def test_indefinite_covariance_fails() -> None:
    _, ps, _ = textbook()
    ps[3] = [[1.0, 0.0], [0.0, -0.5]]
    result = run(p_post=ps)
    assert result.status is Status.FAIL
    assert "not positive semidefinite" in result.reason
    assert result.evidence["covariance"]["min_eigenvalue"] == pytest.approx(-0.5)


def test_singular_innovation_covariance_is_indeterminate() -> None:
    result = run(h=[[0.0, 0.0]], r=[[0.0]])
    assert result.status is Status.INDETERMINATE
    assert "reference filter" in result.reason


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"f": [[1.0, 1.0]]}, "f is not square"),
        ({"h": [[1.0, 0.0, 0.0]]}, "h needs 2 columns"),
        ({"q": [[1.0]]}, "q has shape"),
        ({"r": [[1.0, 0.0], [0.0, 1.0]]}, "r has shape"),
        ({"x0": [0.0]}, "x0 has length"),
        ({"x0": [True, 0.0]}, "invalid x0"),
        ({"p0": [[float("nan"), 0.0], [0.0, 1.0]]}, "invalid p0"),
        ({"measurements": []}, "measurements is empty"),
        ({"measurements": "1234"}, "expected a sequence"),
        ({"measurements": [[1.0], [float("inf")], [1.0], [1.0]]}, "invalid measurements[1]"),
        ({"nis": [1.0]}, "one entry per measurement"),
        ({"x_post": [[0.0, 0.0]] * 3 + [[0.0]]}, "x_post[3] has length"),
        ({"rtol": -1.0}, "invalid rtol"),
        ({"atol": True}, "invalid atol"),
        ({"symmetry_tol": -1.0}, "invalid symmetry_tol"),
        ({"psd_tol": None}, "invalid psd_tol"),
        ({"alpha": 1.0}, "invalid alpha"),
        ({"min_steps": 0}, "invalid min_steps"),
        ({"rtol": None}, "invalid rtol"),
    ],
)
def test_malformed_input_is_indeterminate(overrides: dict, fragment: str) -> None:
    result = run(**overrides)
    assert result.status is Status.INDETERMINATE
    assert fragment in result.reason
    json.loads(result.to_json())


def test_inputs_are_keyword_only_and_required() -> None:
    with pytest.raises(TypeError):
        check_kalman_parity(F, H)  # type: ignore[misc]
    with pytest.raises(TypeError):
        check_kalman_parity(f=F)  # type: ignore[call-arg]
    xs, ps, nis = textbook()
    full = dict(f=F, h=H, q=Q, r=R, x0=X0, p0=P0, measurements=ZS, x_post=xs, p_post=ps, nis=nis)
    with pytest.raises(TypeError):  # alpha, tolerances and min_steps have no defaults
        check_kalman_parity(**full, **TOLS)  # type: ignore[call-arg]


def test_deterministic_across_processes() -> None:
    code = (
        "import json, sys\n"
        "from c5t.verification.packs.control import check_kalman_parity\n"
        "kwargs = json.loads(sys.argv[1])\n"
        "print(check_kalman_parity(**kwargs).to_json())\n"
    )
    xs, ps, nis = textbook()
    kwargs = {
        "f": F,
        "h": H,
        "q": Q,
        "r": R,
        "x0": X0,
        "p0": P0,
        "measurements": ZS,
        "x_post": xs,
        "p_post": ps,
        "nis": nis,
        **TOLS,
        **EXTRA,
    }
    outputs = set()
    for seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": os.pathsep.join(sys.path)}
        done = run_tool(
            [sys.executable, "-c", code, json.dumps(kwargs)],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        outputs.add(done.stdout)
    assert len(outputs) == 1
    assert json.loads(outputs.pop())["status"] == "PASS"
