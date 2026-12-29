"""Kalman filter parity against a reference filterpy ``KalmanFilter``.

The question: *does the filter under test produce the posterior a textbook
linear Kalman filter produces on the same model and measurements?* The caller
declares the model (``F``, ``H``, ``Q``, ``R``), the prior (``x0``, ``P0``), the
measurement sequence and the filter's own per-step output (``x_post``,
``P_post``, ``nis``). filterpy's ``KalmanFilter`` (predict, then Joseph-form
update) is run on the same inputs and is the reference.

Verdicts, in order:

* any input malformed (shape, ``bool``, non-finite, bad tolerance), or the
  reference itself non-finite / not symmetric PSD: ``INDETERMINATE``;
* a claimed ``P_k`` that is not symmetric or not PSD: ``FAIL``;
* a claimed ``x_k``, ``P_k`` or NIS outside ``atol + rtol * |reference|``:
  ``FAIL`` with the worst residual;
* fewer than ``min_steps`` measurements: ``INDETERMINATE`` (too few for a
  chi-square test);
* the claimed average NIS outside the two-sided chi-square interval
  ``[chi2(alpha/2, N*m)/N, chi2(1-alpha/2, N*m)/N]``: ``FAIL``;
* otherwise ``PASS``.

Symmetry is ``max|P - P^T| <= symmetry_tol``; PSD is
``min eig((P + P^T) / 2) >= -psd_tol`` (both required, no defaults). NIS is
``y^T S^-1 y`` with filterpy's innovation ``y`` and innovation covariance ``S``.
filterpy's update is the Joseph form, ``P = (I-KH) P (I-KH)^T + K R K^T``, which
stays symmetric PSD; a filter under test using the short form ``(I-KH) P`` can
differ by rounding, so pick ``rtol``/``atol`` accordingly. Nothing is random, so
there is no seed. No control input (``B u``) in v0.1b.
"""

from __future__ import annotations

import warnings

import numpy as np
from filterpy.kalman import KalmanFilter
from scipy.stats import chi2

from c5t.verification.packs.common import OracleResult, Status, run_check

from ._inputs import as_coefficients, as_matrix, as_number, safe_repr

__all__ = ["KALMAN_CHECK_ID", "check_kalman_parity"]

#: Dotted check id this module reports under.
KALMAN_CHECK_ID = "control.kalman_parity"


class _Invalid(ValueError):
    """Malformed input: becomes ``INDETERMINATE`` with ``evidence``."""

    def __init__(self, reason: str, evidence: dict[str, object]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.evidence = evidence


def _matrix(value: object, field: str, shape: tuple[int, int] | None) -> np.ndarray:
    matrix, error = as_matrix(value, field)
    if matrix is None:
        raise _Invalid(f"invalid {field}", {"errors": [error], f"{field}_repr": safe_repr(value)})
    if shape is not None and matrix.shape != shape:
        raise _Invalid(
            f"{field} has shape {list(matrix.shape)}, expected {list(shape)}",
            {"field": field, "shape": list(matrix.shape), "expected_shape": list(shape)},
        )
    return matrix


def _vector(value: object, field: str, length: int) -> np.ndarray:
    vector, error = as_coefficients(value, field)
    if vector is None:
        raise _Invalid(f"invalid {field}", {"errors": [error], f"{field}_repr": safe_repr(value)})
    if len(vector) != length:
        raise _Invalid(
            f"{field} has length {len(vector)}, expected {length}",
            {"field": field, "length": len(vector), "expected_length": length},
        )
    return np.asarray(vector, dtype=float)


def _steps(value: object, field: str) -> list[object]:
    if isinstance(value, (str, bytes, dict)) or not isinstance(value, (list, tuple, np.ndarray)):
        raise _Invalid(f"invalid {field}: expected a sequence", {f"{field}_repr": safe_repr(value)})
    return list(value)


def _tolerance(value: object, field: str) -> float:
    number, error = as_number(value, field)
    if number is None or number < 0:
        raise _Invalid(
            f"invalid {field}: expected a finite value >= 0",
            {"errors": [error or {"error": "negative tolerance", "field": field}]},
        )
    return number


def _symmetric_psd(
    p: np.ndarray, sym_tol: float, psd_tol: float
) -> tuple[bool, bool, float, float]:
    """``(symmetric, psd, asymmetry, min_eigenvalue)`` of one covariance."""
    asymmetry = float(np.max(np.abs(p - p.T)))
    min_eig = float(np.min(np.linalg.eigvalsh((p + p.T) / 2.0)))
    return asymmetry <= sym_tol, min_eig >= -psd_tol, asymmetry, min_eig


def _reference(f, h, q, r, x0, p0, measurements):
    kf = KalmanFilter(dim_x=f.shape[0], dim_z=h.shape[0])
    kf.F, kf.H, kf.Q, kf.R = f, h, q, r
    kf.x, kf.P = x0.reshape(-1, 1), p0.copy()
    xs, ps, nis = [], [], []
    for z in measurements:
        kf.predict()
        kf.update(z.reshape(-1, 1))
        xs.append(kf.x.ravel().copy())
        ps.append(kf.P.copy())
        nis.append(float((kf.y.T @ kf.SI @ kf.y).item()))
    return xs, ps, nis


def _worst(claimed: np.ndarray, reference: np.ndarray, rtol: float, atol: float) -> dict:
    """Largest ``|claimed - reference| - (atol + rtol |reference|)`` and where."""
    diff = np.abs(claimed - reference)
    excess = diff - (atol + rtol * np.abs(reference))
    index = np.unravel_index(int(np.argmax(excess)), excess.shape)
    return {
        "index": [int(i) for i in index],
        "claimed": float(claimed[index]),
        "reference": float(reference[index]),
        "abs_residual": float(diff[index]),
        "allowed": float(atol + rtol * abs(reference[index])),
        "max_abs_residual": float(np.max(diff)),
        "ok": bool(np.all(excess <= 0.0)),
    }


def _kalman_tolerances(rtol, atol, sym_tol, psd_tol, alpha, min_steps):
    rel = _tolerance(rtol, "rtol")
    abs_ = _tolerance(atol, "atol")
    sym = _tolerance(sym_tol, "symmetry_tol")
    psd_t = _tolerance(psd_tol, "psd_tol")
    a, a_error = as_number(alpha, "alpha")
    if a is None or not 0.0 < a < 1.0:
        raise _Invalid(
            "invalid alpha: expected a finite value in (0, 1)",
            {"errors": [a_error or {"error": "alpha out of range", "field": "alpha"}]},
        )
    if isinstance(min_steps, bool) or not isinstance(min_steps, int) or min_steps < 1:
        raise _Invalid(
            "invalid min_steps: expected a positive int",
            {"min_steps_repr": safe_repr(min_steps)},
        )
    return rel, abs_, sym, psd_t, a


def _state_model(f, h, q, r, x0, p0):
    f_m = _matrix(f, "f", None)
    n = f_m.shape[0]
    if f_m.shape != (n, n):
        raise _Invalid("f is not square", {"f_shape": list(f_m.shape)})
    h_m = _matrix(h, "h", None)
    m = h_m.shape[0]
    if h_m.shape[1] != n:
        raise _Invalid(f"h needs {n} columns", {"h_shape": list(h_m.shape)})
    q_m = _matrix(q, "q", (n, n))
    r_m = _matrix(r, "r", (m, m))
    x0_v = _vector(x0, "x0", n)
    p0_m = _matrix(p0, "p0", (n, n))
    return f_m, h_m, q_m, r_m, x0_v, p0_m, n, m


def _claimed_estimates(measurements, x_post, p_post, nis, m, n):
    zs = [
        _vector(z, f"measurements[{k}]", m)
        for k, z in enumerate(_steps(measurements, "measurements"))
    ]
    steps = len(zs)
    if steps == 0:
        raise _Invalid("measurements is empty", {})
    xs = _steps(x_post, "x_post")
    ps = _steps(p_post, "p_post")
    ns = _steps(nis, "nis")
    if not len(xs) == len(ps) == len(ns) == steps:
        raise _Invalid(
            "x_post, p_post and nis need one entry per measurement",
            {"steps": steps, "x_post": len(xs), "p_post": len(ps), "nis": len(ns)},
        )
    claimed_x = np.array([_vector(x, f"x_post[{k}]", n) for k, x in enumerate(xs)])
    claimed_p = np.array([_matrix(p, f"p_post[{k}]", (n, n)) for k, p in enumerate(ps)])
    claimed_nis = np.asarray(_vector(ns, "nis", steps))
    return zs, steps, claimed_x, claimed_p, claimed_nis


def _reference_estimates(f_m, h_m, q_m, r_m, x0_v, p0_m, zs, evidence):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            ref_x, ref_p, ref_nis = _reference(f_m, h_m, q_m, r_m, x0_v, p0_m, zs)
        except np.linalg.LinAlgError as exc:
            evidence["error"] = {"error": type(exc).__name__, "message": str(exc)}
            return OracleResult(
                check=KALMAN_CHECK_ID,
                status=Status.INDETERMINATE,
                evidence=evidence,
                reason="reference filter failed: innovation covariance is singular",
            )
    ref_x, ref_p, ref_nis = np.array(ref_x), np.array(ref_p), np.array(ref_nis)
    if caught or not all(np.all(np.isfinite(a)) for a in (ref_x, ref_p, ref_nis)):
        evidence["warnings"] = [str(w.message) for w in caught]
        return OracleResult(
            check=KALMAN_CHECK_ID,
            status=Status.INDETERMINATE,
            evidence=evidence,
            reason="reference filter produced non-finite values or numerical warnings",
        )
    return ref_x, ref_p, ref_nis


def _reference_covariance(ref_p, sym, psd_t, evidence):
    for k, p in enumerate(ref_p):
        symmetric, psd, _, min_eig = _symmetric_psd(p, sym, psd_t)
        if not (symmetric and psd):
            evidence["reference_p_step"] = k
            evidence["reference_p_min_eigenvalue"] = min_eig
            return OracleResult(
                check=KALMAN_CHECK_ID,
                status=Status.INDETERMINATE,
                evidence=evidence,
                reason=f"reference covariance at step {k} is not symmetric PSD",
            )
    return None


def _claimed_covariance(claimed_p, sym, psd_t, evidence):
    covariance_checks = []
    for k, p in enumerate(claimed_p):
        symmetric, psd, asymmetry, min_eig = _symmetric_psd(p, sym, psd_t)
        covariance_checks.append({"step": k, "max_asymmetry": asymmetry, "min_eigenvalue": min_eig})
        if not (symmetric and psd):
            evidence["covariance"] = covariance_checks[-1]
            what = "not symmetric" if not symmetric else "not positive semidefinite"
            return OracleResult(
                check=KALMAN_CHECK_ID,
                status=Status.FAIL,
                evidence=evidence,
                reason=f"claimed covariance P at step {k} is {what}",
            )
    evidence["claimed_min_eigenvalue"] = min(c["min_eigenvalue"] for c in covariance_checks)
    evidence["claimed_max_asymmetry"] = max(c["max_asymmetry"] for c in covariance_checks)
    return None


def _innovation_test(steps, m, a, claimed_nis, evidence):
    dof = steps * m
    lower, upper = (float(chi2.ppf(q_, dof)) / steps for q_ in (a / 2, 1 - a / 2))
    mean_nis = float(np.mean(claimed_nis))
    evidence["nis_test"] = {
        "alpha": a,
        "steps": steps,
        "dim_z": m,
        "dof": dof,
        "mean_nis": mean_nis,
        "lower": lower,
        "upper": upper,
        "ok": lower <= mean_nis <= upper,
    }
    return mean_nis, lower, upper


def _parity_verdict(residuals, evidence, rel, abs_, mean_nis, lower, upper):
    evidence["residuals"] = residuals
    worst = max(item["max_abs_residual"] for item in residuals.values())
    failed = [name for name, item in residuals.items() if not item["ok"]]
    if failed:
        first = residuals[failed[0]]
        return OracleResult(
            check=KALMAN_CHECK_ID,
            status=Status.FAIL,
            value=worst,
            tolerance={"rtol": rel, "atol": abs_},
            evidence=evidence,
            reason=(
                f"{', '.join(failed)} disagree with the reference: {failed[0]} at index "
                f"{first['index']} is {first['claimed']:.6g}, reference {first['reference']:.6g}"
            ),
        )
    if not evidence["nis_test"]["ok"]:
        return OracleResult(
            check=KALMAN_CHECK_ID,
            status=Status.FAIL,
            value=mean_nis,
            evidence=evidence,
            reason=(
                f"mean NIS {mean_nis:.6g} outside the chi-square interval "
                f"[{lower:.6g}, {upper:.6g}]"
            ),
        )
    return OracleResult(
        check=KALMAN_CHECK_ID,
        status=Status.PASS,
        value=worst,
        tolerance={"rtol": rel, "atol": abs_},
        evidence=evidence,
    )


def _compare_filter(model, estimates, tolerances, alpha):
    f_m, h_m, q_m, r_m, x0_v, p0_m = model
    zs, claimed_x, claimed_p, claimed_nis = estimates
    rel, abs_, sym, psd_t = tolerances
    n, m, steps = f_m.shape[0], h_m.shape[0], len(zs)
    evidence: dict[str, object] = {
        "reference": "filterpy.kalman.KalmanFilter (predict, Joseph-form update)",
        "dim_x": n,
        "dim_z": m,
        "steps": steps,
        "tolerance": {"rtol": rel, "atol": abs_, "symmetry_tol": sym, "psd_tol": psd_t},
        "comparison": "|claimed - reference| <= atol + rtol * |reference|",
    }

    parsed = _reference_estimates(f_m, h_m, q_m, r_m, x0_v, p0_m, zs, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    ref_x, ref_p, ref_nis = parsed
    problem = _reference_covariance(ref_p, sym, psd_t, evidence)
    if problem is not None:
        return problem

    evidence["reference_nis"] = ref_nis.tolist()
    evidence["reference_mean_nis"] = float(np.mean(ref_nis))

    problem = _claimed_covariance(claimed_p, sym, psd_t, evidence)
    if problem is not None:
        return problem

    mean_nis, lower, upper = _innovation_test(steps, m, alpha, claimed_nis, evidence)

    residuals = {
        "x_post": _worst(claimed_x, ref_x, rel, abs_),
        "p_post": _worst(claimed_p, ref_p, rel, abs_),
        "nis": _worst(claimed_nis, ref_nis, rel, abs_),
    }
    return _parity_verdict(residuals, evidence, rel, abs_, mean_nis, lower, upper)


def _check(
    f,
    h,
    q,
    r,
    x0,
    p0,
    measurements,
    x_post,
    p_post,
    nis,
    rtol,
    atol,
    sym_tol,
    psd_tol,
    alpha,
    min_steps,
) -> OracleResult:
    try:
        rel, abs_, sym, psd_t, a = _kalman_tolerances(
            rtol, atol, sym_tol, psd_tol, alpha, min_steps
        )
        f_m, h_m, q_m, r_m, x0_v, p0_m, n, m = _state_model(f, h, q, r, x0, p0)
        zs, steps, claimed_x, claimed_p, claimed_nis = _claimed_estimates(
            measurements, x_post, p_post, nis, m, n
        )
    except _Invalid as exc:
        return OracleResult(
            check=KALMAN_CHECK_ID,
            status=Status.INDETERMINATE,
            evidence=exc.evidence,
            reason=exc.reason,
        )

    if steps < min_steps:
        return OracleResult(
            check=KALMAN_CHECK_ID,
            status=Status.INDETERMINATE,
            evidence={"steps": steps, "min_steps": min_steps},
            reason=(
                f"too few measurements for a NIS chi-square test: {steps} < min_steps {min_steps}"
            ),
        )

    model = (f_m, h_m, q_m, r_m, x0_v, p0_m)
    estimates = (zs, claimed_x, claimed_p, claimed_nis)
    return _compare_filter(model, estimates, (rel, abs_, sym, psd_t), a)


def check_kalman_parity(
    *,
    f: object,
    h: object,
    q: object,
    r: object,
    x0: object,
    p0: object,
    measurements: object,
    x_post: object,
    p_post: object,
    nis: object,
    rtol: object,
    atol: object,
    symmetry_tol: object,
    psd_tol: object,
    alpha: object,
    min_steps: object,
) -> OracleResult:
    """Compare a filter's per-step posterior and NIS with a filterpy reference.

    Args (all keyword-only and required, in the model's own units):
        f, h, q, r: ``F`` (n x n), ``H`` (m x n), ``Q`` (n x n), ``R`` (m x m).
        x0, p0: prior mean (length n) and covariance (n x n) before step 0.
        measurements: N measurements, each of length m.
        x_post, p_post, nis: the filter-under-test's posterior mean (N x n),
            covariance (N x n x n) and NIS (N) after each update.
        rtol, atol: finite, ``>= 0``; parity of x, P and NIS with the reference.
        symmetry_tol, psd_tol: finite, ``>= 0``, absolute: ``max|P - P^T|`` must be
            ``<= symmetry_tol`` and ``min eig >= -psd_tol``.
        alpha: chi-square significance in ``(0, 1)``: the mean claimed NIS must lie
            in ``[chi2(alpha/2, N*m)/N, chi2(1-alpha/2, N*m)/N]``.
        min_steps: positive int; ``N < min_steps`` is ``INDETERMINATE``.

    Returns ``PASS``/``FAIL``/``INDETERMINATE`` under ``control.kalman_parity``;
    ``value`` is the largest absolute residual. Never raises.
    """
    model = (f, h, q, r, x0, p0)
    estimates = (measurements, x_post, p_post, nis)
    tolerances = (rtol, atol, symmetry_tol, psd_tol)
    return run_check(KALMAN_CHECK_ID, _check, *model, *estimates, *tolerances, alpha, min_steps)
