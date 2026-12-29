"""Lyapunov LMI tests against the real CVXPY solver (no mocks, no network)."""

from __future__ import annotations

import json
from importlib import metadata

import numpy as np
import pytest

from c5t.verification.packs.common import Status
from c5t.verification.packs.control import check_lyapunov_lmi
from c5t.verification.packs.control.lyapunov import LYAPUNOV_CHECK_ID

STABLE = [[0, 1], [-2, -3]]
UNSTABLE = [[0, 1], [2, -1]]
EYE = [[1, 0], [0, 1]]


def lmi(a: object, **kwargs: object):
    return check_lyapunov_lmi(a, **{"q": EYE, "tol": 1e-6, **kwargs})  # type: ignore[arg-type]


def test_stable_passes_with_certificate() -> None:
    result = lmi(STABLE)
    assert result.check == LYAPUNOV_CHECK_ID == "control.lyapunov_lmi"
    assert result.status is Status.PASS
    for key in ("p", "p_eigenvalues", "solver", "cvxpy_version"):
        assert key in result.evidence
    assert min(result.evidence["p_eigenvalues"]) > 0  # type: ignore[type-var]


def test_unstable_fails_with_counterexample() -> None:
    result = lmi(UNSTABLE)
    assert result.status is Status.FAIL
    assert result.evidence["counterexample_eigenvalue"][0] > 0  # type: ignore[index]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"a": [[1, 2, 3], [4, 5, 6]]},
        {"a": [[1, 2], [3]]},
        {"a": "nope"},
        {"a": STABLE, "q": [[1, 0], [0, -1]]},
        {"a": STABLE, "q": [[1, 2], [0, 1]]},
        {"a": STABLE, "q": [[1]]},
        {"a": STABLE, "tol": 0},
        {"a": STABLE, "tol": True},
        {"a": STABLE, "solver": "NO_SUCH_SOLVER"},
    ],
)
def test_bad_input_is_indeterminate(kwargs: dict[str, object]) -> None:
    kwargs = {"a": STABLE, **kwargs}
    assert lmi(**kwargs).status is Status.INDETERMINATE


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf")])
def test_bool_and_non_finite_entries(bad: object) -> None:
    assert lmi([[bad, 1], [-2, -3]]).status is Status.INDETERMINATE


def test_q_is_required() -> None:
    with pytest.raises(TypeError):
        check_lyapunov_lmi(STABLE, tol=1e-9)  # type: ignore[call-arg]


def test_deterministic_json() -> None:
    first = json.dumps(lmi(STABLE).evidence, sort_keys=True, allow_nan=False)
    assert first == json.dumps(lmi(STABLE).evidence, sort_keys=True, allow_nan=False)


def _jordan(scale: float) -> list[list[float]]:
    """4x4 Jordan block at lambda = -1e-6 * scale, rotated so eig() scatters it."""
    rng = np.random.default_rng(0)
    q, _ = np.linalg.qr(rng.standard_normal((4, 4)))
    block = -1e-6 * np.eye(4) + np.diag([1.0, 1.0, 1.0], 1)
    return (scale * q @ block @ q.T).tolist()


def test_defective_eigenvalue_noise_is_not_fail() -> None:
    a = _jordan(1e3)  # true Re(lambda) = -1e-3; numerical scatter is ~1e-1
    assert max(np.linalg.eigvals(a).real) >= 1e-4  # unscaled tol would say FAIL
    result = lmi(a, q=np.eye(4).tolist(), tol=1e-4)
    assert result.status is not Status.FAIL
    assert result.evidence["fail_threshold"] > 1e-4


def test_solver_versions_recorded() -> None:
    evidence = lmi(STABLE).evidence
    assert evidence["solver_version"] == metadata.version("clarabel")
    assert evidence["cvxpy_version"] == metadata.version("cvxpy")
