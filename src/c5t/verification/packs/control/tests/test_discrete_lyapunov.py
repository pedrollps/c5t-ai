"""Test discrete lyapunov, including stable discrete system passes."""

from __future__ import annotations

import numpy as np

from c5t.verification.packs.common import Status
from c5t.verification.packs.control import check_lyapunov_discrete


def test_stable_discrete_system_passes() -> None:
    result = check_lyapunov_discrete([[0.5]], q=[[1.0]], tol=1e-9)
    assert result.status is Status.PASS
    assert float(result.evidence["spectral_radius"]) == 0.5
    assert result.evidence["p_eigenvalues"][0] > 0


def test_unstable_discrete_system_fails() -> None:
    result = check_lyapunov_discrete([[1.2]], q=[[1.0]], tol=1e-9)
    assert result.status is Status.FAIL
    assert result.evidence["spectral_radius"] > 1


def test_bad_input_and_negative_q_are_indeterminate() -> None:
    assert check_lyapunov_discrete([[1.0]], q=[[-1.0]], tol=1e-9).status is Status.INDETERMINATE
    assert check_lyapunov_discrete([[1.0]], q=[[1.0]], tol=0).status is Status.INDETERMINATE
    assert check_lyapunov_discrete([[1.0, 2.0]], q=[[1.0]], tol=1e-9).status is Status.INDETERMINATE


def test_certificate_is_reverified_not_trusted() -> None:
    result = check_lyapunov_discrete(np.array([[0.2, 0.1], [0.0, 0.3]]), q=np.eye(2), tol=1e-8)
    assert result.status is Status.PASS
    assert result.evidence["lmi_residual"] <= 1e-8
