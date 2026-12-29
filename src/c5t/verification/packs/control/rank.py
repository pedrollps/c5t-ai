"""Rank of the controllability or observability matrix, with two oracles.

The question is *can this pair reach every state* (controllability) or *can
every state be seen in the output* (observability). Two independent tests
answer it, and the verdict needs both to agree:

* **Krylov + SVD.** The rank of ``[B, A B, ..., A^(n-1) B]`` (or
  ``[C; C A; ...; C A^(n-1)]``), read from its singular values. A singular
  value counts as non-zero when it is strictly above ``rtol * sigma_max``.
* **PBH.** For every eigenvalue ``lambda`` of ``A``, the rank of
  ``[lambda I - A, B]`` (or ``[lambda I - A; C]``), with the same ``rtol``.
  The pair is full rank iff every one of these has rank ``n``.

Both tolerances come from the caller -- ``rtol`` for the rank and ``min_gap``
for the confidence -- because no default is right for every scaling. The
Krylov rank ``r`` is only trusted when the singular values have a clear gap at
it: ``sigma_r / sigma_(r+1) >= min_gap``, where ``sigma_(n+1)`` is taken as
the noise floor ``rtol * sigma_max`` (so a full-rank answer still needs its
smallest singular value well above the floor). A gap below ``min_gap`` is an
ambiguous rank, and a Krylov/PBH disagreement is a numerical rank nobody can
vouch for: both are ``INDETERMINATE``, never a lucky ``PASS``/``FAIL``.

The Krylov matrix of a badly scaled pair (eigenvalues spread over many
decades) has singular values that collapse long before the pair loses rank;
PBH works on ``lambda I - A`` directly and does not suffer the powers of ``A``.
That is why it is the cross-check here.

Matrices are in the system's own units; nothing is scaled or converted.
"""

from __future__ import annotations

import math
import warnings

import numpy as np

from c5t.verification.packs.common import OracleResult, Status

from ._inputs import as_matrix, as_number, safe_repr

__all__ = ["KINDS", "RANK_CHECK_ID", "check_rank"]

#: Dotted check id this module reports under.
RANK_CHECK_ID = "control.rank"

#: Kinds of rank this check can judge.
KINDS: tuple[str, ...] = ("controllability", "observability")


def _blocks_controllability(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Build ``[B, A B, A^2 B, ...]`` without an unrolled power loop."""
    blocks = [b]
    current = b
    for _ in range(a.shape[0] - 1):
        current = a @ current
        blocks.append(current)
    return np.concatenate(blocks, axis=1)


def _blocks_observability(a: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Build ``[C; C A; C A^2; ...]`` without an unrolled power loop."""
    blocks = [c]
    current = c
    for _ in range(a.shape[0] - 1):
        current = current @ a
        blocks.append(current)
    return np.concatenate(blocks, axis=0)


def _svd_rank(matrix: np.ndarray, rtol: float) -> tuple[int, list[float], float]:
    """Return ``(rank, singular_values, floor)`` from one SVD.

    ``floor = rtol * sigma_max``; a singular value counts when strictly above.
    """
    values = [float(value) for value in np.linalg.svd(matrix, compute_uv=False).tolist()]
    floor = rtol * values[0] if values else 0.0
    return sum(1 for value in values if value > floor), values, floor


def _gap(rank: int, values: list[float], floor: float) -> float | None:
    """``sigma_r / sigma_(r+1)``, with ``sigma_(n+1)`` taken as the floor.

    ``None`` for rank 0: every singular value is exactly zero, so the rank is
    not ambiguous.
    """
    if rank == 0:
        return None
    following = values[rank] if rank < len(values) else floor
    return math.inf if following == 0.0 else values[rank - 1] / following


def _pbh(a: np.ndarray, b: np.ndarray, kind: str, rtol: float) -> list[dict[str, object]]:
    """PBH rank of ``[lambda I - A, B]`` / ``[lambda I - A; C]`` per eigenvalue."""
    order = a.shape[0]
    tests: list[dict[str, object]] = []
    for eigenvalue in np.linalg.eigvals(a):
        shifted = eigenvalue * np.eye(order) - a
        stacked = np.hstack([shifted, b]) if kind == "controllability" else np.vstack([shifted, b])
        rank, _, _ = _svd_rank(stacked, rtol)
        tests.append({"eigenvalue": [float(eigenvalue.real), float(eigenvalue.imag)], "rank": rank})
    return tests


def _invalid(evidence: dict[str, object], reason: str) -> OracleResult:
    """One ``INDETERMINATE`` verdict from already-collected evidence."""
    return OracleResult(
        check=RANK_CHECK_ID, status=Status.INDETERMINATE, evidence=evidence, reason=reason
    )


def _rank_tolerances(rtol, min_gap, evidence):
    relative, rtol_error = as_number(rtol, "rtol")
    if relative is None or not 0.0 < relative < 1.0:
        evidence["rtol_repr"] = safe_repr(rtol)
        evidence["errors"] = [rtol_error or {"error": "rtol outside (0, 1)", "field": "rtol"}]
        return _invalid(evidence, "invalid rtol: expected 0 < rtol < 1")

    gap_required, gap_error = as_number(min_gap, "min_gap")
    if gap_required is None or not gap_required > 1.0:
        evidence["min_gap_repr"] = safe_repr(min_gap)
        evidence["errors"] = [gap_error or {"error": "min_gap not above 1", "field": "min_gap"}]
        return _invalid(evidence, "invalid min_gap: expected min_gap > 1")
    return relative, gap_required


def _rank_matrices(a, b, evidence):
    matrix_a, a_error = as_matrix(a, "a")
    if matrix_a is None:
        evidence["a_repr"] = safe_repr(a)
        evidence["errors"] = [a_error]
        return _invalid(evidence, "invalid state matrix a")

    matrix_b, b_error = as_matrix(b, "b")
    if matrix_b is None:
        evidence["b_repr"] = safe_repr(b)
        evidence["errors"] = [b_error]
        return _invalid(evidence, "invalid input matrix b")
    return matrix_a, matrix_b


def _rank_dimensions(matrix_a, matrix_b, order, relative, gap_required, kind, evidence):
    evidence["a_shape"] = list(matrix_a.shape)
    evidence["b_shape"] = list(matrix_b.shape)
    evidence["system_order"] = order
    evidence["required_rank"] = order
    evidence["tolerance"] = {"rtol": relative, "min_gap": gap_required}

    if matrix_a.shape[0] != matrix_a.shape[1]:
        return _invalid(evidence, "state matrix a is not square")
    if kind == "controllability" and matrix_b.shape[0] != order:
        return _invalid(
            evidence,
            f"controllability needs b with {order} rows (n by m), got {matrix_b.shape[0]}",
        )
    if kind == "observability" and matrix_b.shape[1] != order:
        return _invalid(
            evidence,
            f"observability needs b with {order} columns (p by n), got {matrix_b.shape[1]}",
        )
    return None


def _measure_rank(kind, matrix_a, matrix_b, relative, evidence):
    # Block build, SVD and PBH all sit under a warning guard: this repo treats
    # a warning as an error, and an overflowed matmul hands back infs that only
    # fail later, inside the SVD. A pair that cannot be judged numerically is
    # INDETERMINATE, not a traceback.
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            if kind == "controllability":
                block = _blocks_controllability(matrix_a, matrix_b)
            else:
                block = _blocks_observability(matrix_a, matrix_b)
            evidence[kind + "_matrix_shape"] = list(block.shape)
            rank, singular_values, floor = _svd_rank(block, relative)
            pbh = _pbh(matrix_a, matrix_b, kind, relative)
    except np.linalg.LinAlgError as exc:
        evidence["error"] = type(exc).__name__
        evidence["message"] = str(exc)
        return _invalid(evidence, "singular value or eigenvalue decomposition did not converge")

    warnings_seen = [
        {"category": warning.category.__name__, "message": str(warning.message)}
        for warning in caught
    ]
    if warnings_seen:
        evidence["warnings"] = warnings_seen
        return _invalid(evidence, "numerical warnings while building or decomposing the matrices")
    return rank, singular_values, floor, pbh


def _rank_verdict(rank, singular_values, floor, pbh, order, gap_required, evidence, kind):
    gap = _gap(rank, singular_values, floor)
    pbh_full = all(test["rank"] == order for test in pbh)
    evidence["rank"] = rank
    evidence["rank_deficit"] = order - rank
    evidence["singular_values"] = singular_values
    evidence["sigma_max"] = singular_values[0]
    evidence["threshold"] = floor
    evidence["gap"] = gap if gap is None or math.isfinite(gap) else "inf"
    evidence["gap_definition"] = "sigma_r / sigma_(r+1), sigma_(n+1) = rtol * sigma_max"
    evidence["pbh"] = pbh
    evidence["pbh_full_rank"] = pbh_full

    if gap is not None and gap < gap_required:
        return _invalid(
            evidence,
            f"ambiguous rank: singular-value gap {gap:.3g} at rank {rank} is below "
            f"the required {gap_required:.3g}",
        )
    if pbh_full != (rank == order):
        return _invalid(
            evidence,
            f"Krylov rank {rank} and the PBH test disagree on full rank {order}: "
            "the pair is numerically undecidable at this tolerance",
        )

    if rank == order:
        return OracleResult(
            check=RANK_CHECK_ID,
            status=Status.PASS,
            value=rank,
            unit="1",
            evidence=evidence,
        )

    return OracleResult(
        check=RANK_CHECK_ID,
        status=Status.FAIL,
        value=rank,
        unit="1",
        evidence=evidence,
        reason=(
            f"{kind} matrix has rank {rank}, below the required {order} (deficit {order - rank})"
        ),
    )


def _assess_rank(kind, matrix_a, matrix_b, relative, evidence, order, gap_required):
    parsed = _measure_rank(kind, matrix_a, matrix_b, relative, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    rank, singular_values, floor, pbh = parsed

    return _rank_verdict(rank, singular_values, floor, pbh, order, gap_required, evidence, kind)


def check_rank(
    a: object,
    b: object,
    *,
    kind: object = "controllability",
    rtol: object,
    min_gap: object,
) -> OracleResult:
    """Judge the rank of a controllability or observability matrix.

    Args:
        a: The square state matrix ``A``, ``n`` by ``n``.
        b: ``B`` (``n`` by ``m``) for controllability, or ``C`` (``p`` by ``n``)
            for observability.
        kind: ``"controllability"`` or ``"observability"``.
        rtol: Relative singular-value tolerance, ``0 < rtol < 1``. Required.
        min_gap: Smallest ``sigma_r / sigma_(r+1)`` that makes the rank
            unambiguous, ``> 1``. Required.

    Returns:
        ``PASS`` when both oracles agree on rank ``n``, ``FAIL`` when both agree
        it is defective (with the deficit and the singular values in
        ``evidence``), ``INDETERMINATE`` for invalid input, an ambiguous gap, a
        Krylov/PBH disagreement, or a numerical failure. Never raises.
    """
    evidence: dict[str, object] = {"kind_repr": safe_repr(kind)}
    if not isinstance(kind, str) or kind not in KINDS:
        evidence["kinds"] = list(KINDS)
        return _invalid(evidence, f"unsupported kind: expected one of {', '.join(KINDS)}")

    evidence["kind"] = kind

    parsed = _rank_tolerances(rtol, min_gap, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    relative, gap_required = parsed

    parsed = _rank_matrices(a, b, evidence)
    if isinstance(parsed, OracleResult):
        return parsed
    matrix_a, matrix_b = parsed

    order = matrix_a.shape[0]
    problem = _rank_dimensions(matrix_a, matrix_b, order, relative, gap_required, kind, evidence)
    if problem is not None:
        return problem

    return _assess_rank(kind, matrix_a, matrix_b, relative, evidence, order, gap_required)
