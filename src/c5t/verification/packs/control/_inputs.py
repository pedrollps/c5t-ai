"""Input validation shared by the control checks.

Every check here answers a question about a numeric model, so the front door is
the same for all of them: accept a sequence of plain ``int``/``float`` values
(never ``bool``, which is an ``int`` in disguise), require every value to be
finite, and report anything else as evidence instead of raising. Coefficients
and matrix entries are in the system's own units -- nothing is converted here.

``as_coefficients``/``as_matrix``/``as_number`` return ``(value, None)`` on
success and ``(None, error_evidence)`` on failure; the caller decides what a
bad input means (always ``INDETERMINATE``). ``safe_repr`` is the only way a
raw input may reach evidence: it always returns a ``str``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from numbers import Real

import numpy as np

__all__ = ["as_coefficients", "as_matrix", "as_number", "safe_repr"]


def safe_repr(value: object) -> str:
    """Render any input as a JSON-safe string for evidence.

    ``repr`` of a hostile object may itself raise, so the fallback is a type
    name. The result is always a ``str``, which is what evidence may hold.
    """
    try:
        return repr(value)
    except Exception:  # a broken __repr__ must not escape the check
        return f"<unrepresentable {type(value).__name__}>"


def _is_sequence(value: object) -> bool:
    """True for list/tuple/range/ndarray, false for strings, mappings, sets."""
    if isinstance(value, (str, bytes, bytearray)):
        return False
    return isinstance(value, (Sequence, np.ndarray))


def as_number(item: object, field: str) -> tuple[float | None, dict[str, object] | None]:
    """Normalise one entry to a finite ``float``; ``bool`` is not a number here."""
    if isinstance(item, bool) or not isinstance(item, Real):
        return None, {
            "error": "not a real number",
            "field": field,
            "input_type": type(item).__name__,
            "input_repr": safe_repr(item),
        }
    try:
        number = float(item)
    except OverflowError:
        return None, {"error": "not representable as a finite float", "field": field}
    if not math.isfinite(number):
        return None, {"error": "non-finite number", "field": field, "value": safe_repr(item)}
    return number, None


def _row(value: object, index: int) -> tuple[list[object] | None, dict[str, object] | None]:
    """Normalise one matrix row to a plain list."""
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, (Sequence, np.ndarray)):
        return None, {
            "error": "row is not a sequence",
            "row": index,
            "input_type": type(value).__name__,
            "input_repr": safe_repr(value),
        }
    if isinstance(value, np.ndarray):
        if value.ndim != 1:
            return None, {"error": "row is not one-dimensional", "row": index, "ndim": value.ndim}
        return list(value), None
    return list(value), None


def as_coefficients(
    value: object, field: str
) -> tuple[list[float] | None, dict[str, object] | None]:
    """Accept a non-empty sequence of finite ``int``/``float`` coefficients."""
    if not _is_sequence(value):
        return None, {
            "error": "not a coefficient sequence",
            "field": field,
            "input_type": type(value).__name__,
            "input_repr": safe_repr(value),
        }
    items = list(value)
    if not items:
        return None, {"error": "empty coefficient sequence", "field": field}

    coefficients: list[float] = []
    for index, item in enumerate(items):
        number, error = as_number(item, field)
        if error is not None:
            return None, {**error, "index": index}
        coefficients.append(number)
    return coefficients, None


def _numeric_matrix(rows, field):
    matrix: list[list[float]] = []
    for row_index, row in enumerate(rows):
        normalised_row: list[float] = []
        for column_index, item in enumerate(row):
            number, error = as_number(item, field)
            if error is not None:
                return None, {**error, "index": [row_index, column_index]}
            normalised_row.append(number)
        matrix.append(normalised_row)
    return np.asarray(matrix, dtype=float), None


def _validate_rows(rows, field):
    if not rows:
        return None, {"error": "empty matrix", "field": field}

    width = len(rows[0])
    if width == 0:
        return None, {"error": "empty matrix row", "field": field, "row": 0}
    for index, row in enumerate(rows):
        if len(row) != width:
            return None, {
                "error": "ragged matrix",
                "field": field,
                "row": index,
                "expected_width": width,
                "actual_width": len(row),
            }
    return None


def as_matrix(value: object, field: str) -> tuple[np.ndarray | None, dict[str, object] | None]:
    """Accept a non-empty, rectangular matrix of finite ``int``/``float`` values."""
    if not _is_sequence(value):
        return None, {
            "error": "not a matrix",
            "field": field,
            "input_type": type(value).__name__,
            "input_repr": safe_repr(value),
        }

    if isinstance(value, np.ndarray):
        if value.ndim != 2:
            return None, {
                "error": "matrix is not two-dimensional",
                "field": field,
                "ndim": value.ndim,
            }
        rows = [list(row) for row in value]
    else:
        rows = []
        for index, row in enumerate(value):
            normalised, error = _row(row, index)
            if error is not None:
                return None, {**error, "field": field}
            rows.append(normalised)

    problem = _validate_rows(rows, field)
    if problem is not None:
        return problem
    return _numeric_matrix(rows, field)
