"""Discrete-time Lyapunov LMI: ``P > 0`` with ``A^T P A - P <= -Q``.

A discrete system ``x[k+1] = A x[k]`` is Schur-stable iff such a ``P`` exists.
The solver never supplies the verdict alone: ``P`` and the decay matrix are
re-verified with eigenvalues. ``FAIL`` comes from the spectral radius of ``A``
(no certificate can exist); infeasible/inaccurate solver answers are
``INDETERMINATE``.
"""

from __future__ import annotations

from importlib import metadata

import numpy as np

from c5t.verification.packs.common import OracleResult, Status

from ._inputs import as_matrix, as_number, safe_repr

__all__ = ["DISCRETE_LYAPUNOV_CHECK_ID", "check_lyapunov_discrete"]

DISCRETE_LYAPUNOV_CHECK_ID = "control.lyapunov_discrete"


def _result(status: Status, evidence: dict[str, object], reason: str | None) -> OracleResult:
    return OracleResult(
        check=DISCRETE_LYAPUNOV_CHECK_ID, status=status, evidence=evidence, reason=reason
    )


def _discrete_spectrum(matrix_a, matrix_q, evidence):
    evidence["a_shape"] = list(matrix_a.shape)
    evidence["q_shape"] = list(matrix_q.shape)
    if matrix_a.shape[0] != matrix_a.shape[1]:
        return _result(Status.INDETERMINATE, evidence, "state matrix a is not square")
    if matrix_q.shape != matrix_a.shape:
        return _result(Status.INDETERMINATE, evidence, "q must have the same shape as a")
    if not np.array_equal(matrix_q, matrix_q.T):
        return _result(Status.INDETERMINATE, evidence, "q is not symmetric")
    try:
        q_min = float(np.linalg.eigvalsh(matrix_q)[0])
        eigenvalues = np.linalg.eigvals(matrix_a)
    except np.linalg.LinAlgError:
        return _result(Status.INDETERMINATE, evidence, "eigenvalue decomposition did not converge")
    if not q_min > 0.0:
        evidence["q_min_eigenvalue"] = q_min
        return _result(Status.INDETERMINATE, evidence, "q is not positive definite")
    return eigenvalues


def _check_spectral_radius(eigenvalues, matrix_a, margin, evidence):
    radius = max(abs(value) for value in eigenvalues)
    threshold = 1.0 + margin * max(1.0, float(np.linalg.norm(matrix_a)))
    evidence["spectral_radius"] = float(radius)
    evidence["fail_threshold"] = threshold
    if radius >= threshold:
        evidence["counterexample_eigenvalue"] = max(
            ([float(v.real), float(v.imag)] for v in eigenvalues), key=lambda p: abs(complex(*p))
        )
        return _result(
            Status.FAIL,
            evidence,
            f"spectral radius {radius:.6g} >= {threshold:.6g}: no discrete Lyapunov P exists",
        )
    return None


def _discrete_solver(solver, evidence):
    try:
        import cvxpy as cp
    except ImportError:
        return _result(Status.INDETERMINATE, evidence, "cvxpy is not installed")
    evidence["cvxpy_version"] = cp.__version__
    if not isinstance(solver, str) or solver not in cp.installed_solvers():
        evidence["installed_solvers"] = sorted(cp.installed_solvers())
        return _result(Status.INDETERMINATE, evidence, "requested solver is not installed")
    evidence["solver"] = solver
    try:
        evidence["solver_version"] = metadata.version(solver.lower())
    except metadata.PackageNotFoundError:
        evidence["solver_version"] = None
    return cp


def _verify_discrete_certificate(cp, order, matrix_a, matrix_q, solver, margin, evidence):
    try:
        p = cp.Variable((order, order), symmetric=True)
        decay = matrix_a.T @ p @ matrix_a - p
        problem = cp.Problem(
            cp.Minimize(cp.trace(p)), [p >> np.eye(order), -(decay + matrix_q) >> 0]
        )
        problem.solve(solver=solver)
        status = str(problem.status)
        evidence["solver_status"] = status
        if status != "optimal" or p.value is None:
            return _result(
                Status.INDETERMINATE, evidence, f"no certificate: solver status {status}"
            )
        found = (p.value + p.value.T) / 2
        p_eigs = np.linalg.eigvalsh(found)
        decay_value = matrix_a.T @ found @ matrix_a - found
        decay_eigs = np.linalg.eigvalsh((decay_value + decay_value.T) / 2)
        residual = float(np.linalg.eigvalsh(decay_value + matrix_q)[-1])
    except Exception as exc:
        evidence["error"] = type(exc).__name__
        evidence["message"] = str(exc)
        return _result(Status.INDETERMINATE, evidence, "solver failed")

    evidence["p"] = found.tolist()
    evidence["p_eigenvalues"] = p_eigs.tolist()
    evidence["decay_eigenvalues"] = decay_eigs.tolist()
    evidence["lmi_residual"] = residual
    if not (p_eigs[0] > 0.0 and decay_eigs[-1] < 0.0 and residual <= margin):
        return _result(Status.INDETERMINATE, evidence, "certificate failed numeric re-verification")
    return _result(
        Status.PASS,
        evidence,
        "P > 0 and A^T P A - P <= -Q verified numerically",
    )


def check_lyapunov_discrete(
    a: object,
    *,
    q: object,
    tol: object,
    solver: object = "CLARABEL",
) -> OracleResult:
    """Prove (or refute) ``A^T P A - P <= -Q`` for ``x[k+1] = A x[k]``."""
    evidence: dict[str, object] = {"solver_requested": safe_repr(solver)}
    margin, tol_error = as_number(tol, "tol")
    if margin is None or not margin > 0.0:
        evidence["tol_repr"] = safe_repr(tol)
        evidence["errors"] = [tol_error or {"error": "tol not above 0", "field": "tol"}]
        return _result(Status.INDETERMINATE, evidence, "invalid tol: expected tol > 0")
    evidence["tolerance"] = {"tol": margin}

    matrix_a, a_error = as_matrix(a, "a")
    if matrix_a is None:
        evidence["a_repr"] = safe_repr(a)
        evidence["errors"] = [a_error]
        return _result(Status.INDETERMINATE, evidence, "invalid state matrix a")
    matrix_q, q_error = as_matrix(q, "q")
    if matrix_q is None:
        evidence["q_repr"] = safe_repr(q)
        evidence["errors"] = [q_error]
        return _result(Status.INDETERMINATE, evidence, "invalid matrix q")
    order = matrix_a.shape[0]
    parsed = _discrete_spectrum(matrix_a, matrix_q, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    eigenvalues = parsed

    problem = _check_spectral_radius(eigenvalues, matrix_a, margin, evidence)
    if problem is not None:
        return problem

    parsed = _discrete_solver(solver, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    cp = parsed

    return _verify_discrete_certificate(cp, order, matrix_a, matrix_q, solver, margin, evidence)
