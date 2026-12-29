"""Lyapunov LMI: does ``P > 0`` with ``A^T P + P A <= -Q`` exist, via CVXPY.

For ``x' = A x`` such a ``P`` exists iff ``A`` is Hurwitz, so the LMI is a
certificate search, and the eigenvalues of ``A`` are the counterexample when it
is not. Three outcomes, none of them a guess:

* ``PASS`` -- the solver returned ``P`` and the check re-verified it *itself*
  with eigenvalues (``lambda_min(P) > 0`` and ``lambda_max(A^T P + P A) < 0``,
  residual of the LMI within ``tol``). A solver status alone is never trusted.
* ``FAIL`` -- ``A`` has an eigenvalue with ``Re >= tol * max(1, norm(A))``; no ``P`` can exist
  (``v* (A^T P + P A) v = 2 Re(lambda) v* P v >= 0``). Needs no solver.
* ``INDETERMINATE`` -- bad input, CVXPY or the named solver missing, a solver
  error, an infeasible/inaccurate answer on a Hurwitz-looking ``A``, or a
  certificate that fails re-verification.

``q`` (symmetric positive definite) and ``tol`` are required: there is no
default decay rate or tolerance that is right for every scaling. Matrices are in
the system's own units; nothing is scaled. CVXPY is imported lazily and the
default solver is CLARABEL, so the answer is deterministic for given inputs.
"""

from __future__ import annotations

from importlib import metadata

import numpy as np

from c5t.verification.packs.common import OracleResult, Status

from ._inputs import as_matrix, as_number, safe_repr

__all__ = ["LYAPUNOV_CHECK_ID", "check_lyapunov_lmi"]

#: Dotted check id this module reports under.
LYAPUNOV_CHECK_ID = "control.lyapunov_lmi"


def _result(status: Status, evidence: dict[str, object], reason: str | None) -> OracleResult:
    return OracleResult(check=LYAPUNOV_CHECK_ID, status=status, evidence=evidence, reason=reason)


def _continuous_spectrum(matrix_a, matrix_q, evidence):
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
    except np.linalg.LinAlgError as exc:
        evidence["error"] = type(exc).__name__
        return _result(Status.INDETERMINATE, evidence, "eigenvalue decomposition did not converge")
    if not q_min > 0.0:
        evidence["q_min_eigenvalue"] = q_min
        return _result(Status.INDETERMINATE, evidence, "q is not positive definite")
    return eigenvalues


def _check_spectral_abscissa(eigenvalues, matrix_a, margin, evidence):
    worst = max(eigenvalues, key=lambda value: value.real)
    evidence["eigenvalues_a"] = sorted(
        ([float(v.real), float(v.imag)] for v in eigenvalues), key=lambda pair: (-pair[0], pair[1])
    )
    evidence["max_real_part"] = float(worst.real)
    scaled = margin * max(1.0, float(np.linalg.norm(matrix_a)))
    evidence["fail_threshold"] = scaled
    if worst.real >= scaled:
        evidence["counterexample_eigenvalue"] = [float(worst.real), float(worst.imag)]
        return _result(
            Status.FAIL,
            evidence,
            f"A has an eigenvalue with real part {worst.real:.6g} >= {scaled:.6g} "
            "(tol * max(1, norm(A))): "
            "no P > 0 with A^T P + P A < 0 exists",
        )
    return None


def _continuous_solver(solver, evidence):
    try:
        import cvxpy as cp
    except ImportError as exc:
        evidence["error"] = type(exc).__name__
        return _result(Status.INDETERMINATE, evidence, "cvxpy is not installed")

    evidence["cvxpy_version"] = cp.__version__
    if not isinstance(solver, str) or solver not in cp.installed_solvers():
        evidence["installed_solvers"] = sorted(cp.installed_solvers())
        return _result(Status.INDETERMINATE, evidence, "requested solver is not installed")
    evidence["solver"] = solver
    try:  # the backend's own version, so a result is reproducible
        evidence["solver_version"] = metadata.version(solver.lower())
    except metadata.PackageNotFoundError:
        evidence["solver_version"] = None
    return cp


def _verify_continuous_certificate(cp, order, matrix_a, matrix_q, solver, margin, evidence):
    try:
        p = cp.Variable((order, order), symmetric=True)
        lmi = matrix_a.T @ p + p @ matrix_a + matrix_q
        problem = cp.Problem(
            cp.Minimize(cp.trace(p)), [p >> np.eye(order), -(lmi + lmi.T) / 2 >> 0]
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
        decay = matrix_a.T @ found + found @ matrix_a
        decay_eigs = np.linalg.eigvalsh((decay + decay.T) / 2)
        residual = float(np.linalg.eigvalsh(decay + matrix_q)[-1])
    except Exception as exc:  # solver, license or warning-as-error: never escapes
        evidence["error"] = type(exc).__name__
        evidence["message"] = str(exc)
        return _result(Status.INDETERMINATE, evidence, "solver failed")

    evidence["p"] = found.tolist()
    evidence["p_eigenvalues"] = [float(v) for v in p_eigs]
    evidence["decay_eigenvalues"] = [float(v) for v in decay_eigs]
    evidence["lmi_residual"] = residual
    if not (p_eigs[0] > 0.0 and decay_eigs[-1] < 0.0 and residual <= margin):
        return _result(Status.INDETERMINATE, evidence, "solver certificate failed re-verification")
    return OracleResult(
        check=LYAPUNOV_CHECK_ID,
        status=Status.PASS,
        value=float(p_eigs[0]),
        unit="1",  # P >= I is imposed, so lambda_min(P) is a ratio to I
        evidence=evidence,
    )


def _continuous_matrices(a, q, evidence):
    matrix_a, a_error = as_matrix(a, "a")
    if matrix_a is None:
        evidence["a_repr"] = safe_repr(a)
        evidence["errors"] = [a_error]
        return _result(Status.INDETERMINATE, evidence, "invalid state matrix a")
    matrix_q, q_error = as_matrix(q, "q")
    if matrix_q is None:
        evidence["q_repr"] = safe_repr(q)
        evidence["errors"] = [q_error]
        return _result(Status.INDETERMINATE, evidence, "invalid matrix q (q is required)")
    return matrix_a, matrix_q


def _continuous_stability(matrix_a, matrix_q, margin, solver, evidence):
    order = matrix_a.shape[0]
    parsed = _continuous_spectrum(matrix_a, matrix_q, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    eigenvalues = parsed

    problem = _check_spectral_abscissa(eigenvalues, matrix_a, margin, evidence)
    if problem is not None:
        return problem

    parsed = _continuous_solver(solver, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    cp = parsed

    return _verify_continuous_certificate(cp, order, matrix_a, matrix_q, solver, margin, evidence)


def check_lyapunov_lmi(
    a: object,
    *,
    q: object,
    tol: object,
    solver: object = "CLARABEL",
) -> OracleResult:
    """Prove (or refute) a quadratic Lyapunov function for ``x' = A x``.

    Args:
        a: Square state matrix ``A``, ``n`` by ``n``, finite ``int``/``float``.
        q: Symmetric positive-definite ``n`` by ``n`` matrix; the LMI is
            ``A^T P + P A + Q <= 0``. Required (no hidden identity).
        tol: ``> 0``. ``FAIL`` needs an eigenvalue with ``Re >= tol``; a
            certificate may leave LMI residual up to ``tol``. Required.
        solver: CVXPY solver name; default ``"CLARABEL"``.

    Returns:
        ``PASS`` with ``P``, its eigenvalues and solver/version in evidence,
        ``FAIL`` with the offending eigenvalue, else ``INDETERMINATE``.
        Never raises.
    """
    evidence: dict[str, object] = {"solver_requested": safe_repr(solver)}

    margin, tol_error = as_number(tol, "tol")
    if margin is None or not margin > 0.0:
        evidence["tol_repr"] = safe_repr(tol)
        evidence["errors"] = [tol_error or {"error": "tol not above 0", "field": "tol"}]
        return _result(Status.INDETERMINATE, evidence, "invalid tol: expected tol > 0")
    evidence["tolerance"] = {"tol": margin}

    parsed = _continuous_matrices(a, q, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    matrix_a, matrix_q = parsed

    return _continuous_stability(matrix_a, matrix_q, margin, solver, evidence)
