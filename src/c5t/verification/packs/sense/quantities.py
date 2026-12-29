"""Reads quantities ({"value": 3.2, "unit": "kJ"}) with one shared Pint registry."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from c5t.verification.packs.sense.result import InputError


@lru_cache(maxsize=1)
def registry() -> Any:
    import pint  # imported here so a missing Pint gives a result, not a traceback

    return pint.UnitRegistry()


def quantity(row: Any, name: str = "quantity") -> Any:
    if not isinstance(row, dict) or "value" not in row or "unit" not in row:
        raise InputError(f"{name} needs value and unit, got {row!r}")
    units = registry()  # a missing Pint raises ImportError here, outside the input checks
    try:
        return units.Quantity(float(row["value"]), str(row["unit"]))
    except (ValueError, TypeError) as exc:
        raise InputError(f"{name}: {exc}") from exc
    except Exception as exc:  # Pint's own errors (unknown unit, bad syntax)
        raise InputError(f"{name}: unit {row['unit']!r} not understood ({exc})") from exc


def dims(q: Any) -> str:
    return str(q.dimensionality)
