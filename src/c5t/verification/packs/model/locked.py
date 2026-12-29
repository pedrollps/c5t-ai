"""Locked parameters from Base B, converted with Pint to the units each model declares."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from c5t.verification.packs.model.reference import Reference
from c5t.verification.packs.model.result import ToolMissingError

_REGISTRY: Any = None


def registry() -> Any:
    """One shared Pint unit registry, or ToolMissingError when Pint is not installed."""
    global _REGISTRY  # noqa: PLW0603 (one registry per process, as Pint advises)
    if _REGISTRY is None:
        try:
            import pint  # noqa: PLC0415 (optional)
        except ImportError as exc:
            raise ToolMissingError("pint is not installed") from exc
        _REGISTRY = pint.UnitRegistry()
    return _REGISTRY


def to_model_units(locked: Mapping[str, Any], units: Mapping[str, str]) -> dict[str, float]:
    """{name: [value, unit]} (or a bare number, already in the model's unit) in model units.

    Unknown names and units of the wrong dimension are input errors (ValueError).
    """
    out: dict[str, float] = {}
    for name, raw in locked.items():
        if name not in units:
            raise ValueError(f"locked parameter {name!r} is not a model parameter")
        if isinstance(raw, int | float):
            out[name] = float(raw)
            continue
        value, unit = raw
        out[name] = convert(float(value), str(unit), units[name], name)
    return out


def convert(value: float, unit: str, target: str, name: str = "value") -> float:
    """value in unit, expressed in target; ValueError when the dimensions differ."""
    ureg = registry()
    try:
        return float(ureg.Quantity(value, unit).to(target).magnitude)
    except Exception as exc:  # pint raises several error kinds
        raise ValueError(f"{name}: cannot convert {unit!r} to {target!r} ({exc})") from exc


def family(model: str) -> str:
    """The model a mutant belongs to: 'dcm' for 'dcm_ke_rpm'."""
    return model.split("_", 1)[0]


def bind(ref: Reference, locked: Mapping[str, Any]) -> Reference:
    """The reference computed from the locked parameters, never from the model's own."""
    from c5t.verification.packs.model.library import (
        PYTHON_MODELS,  # noqa: PLC0415 (avoids an import cycle)
    )

    values = to_model_units(locked, PYTHON_MODELS[ref.model].param_units)
    shown = ", ".join(f"{k} = {v:.6g}" for k, v in sorted(values.items()))
    return replace(
        ref,
        fn=lambda t, p: ref.fn(t, {**p, **values}),
        statement=f"{ref.statement}; locked parameters: {shown}",
    )
