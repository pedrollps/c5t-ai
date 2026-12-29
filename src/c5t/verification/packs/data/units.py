"""Unit conversion with Pint (stand-in for the shared registry in common).

Pint is imported only when a conversion is needed, so a missing Pint becomes a
``ToolMissingError`` (SKIPPED or FAIL ``tool_missing: Pint`` in the check), never a
crash, and a check that needs no conversion still runs without it.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np

from c5t.verification.packs.data.result import InputError, ToolMissingError


def _pint() -> Any:
    try:
        import pint
    except ImportError as exc:
        raise ToolMissingError("tool_missing: Pint") from exc
    return pint


@lru_cache(maxsize=1)
def registry() -> Any:
    return _pint().UnitRegistry()


def convert(values: np.ndarray, from_unit: str, to_unit: str) -> np.ndarray:
    """Values in ``from_unit`` expressed in ``to_unit`` (``rpm`` to ``rad/s`` and so on)."""
    if from_unit == to_unit:
        return values
    pint = _pint()
    ureg = registry()
    try:
        return np.asarray(ureg.Quantity(values, from_unit).to(to_unit).magnitude, dtype=float)
    except (pint.errors.PintError, AttributeError, TypeError, ValueError) as exc:
        raise InputError(f"cannot convert {from_unit!r} to {to_unit!r}: {exc}") from exc


def rate_unit(unit: str) -> str:
    """The unit of a rate of change of ``unit`` (per second)."""
    return f"({unit})/s" if unit != "1" else "1/s"
