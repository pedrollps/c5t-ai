"""Reads the model under test: mesh levels, boundary values and material the worker set up.

The model is not locked; it is what the check judges. Its sha256 goes into the receipt so the
verdict names exactly which setup it was about.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .result import InputError

ELEMENTS = ("P1",)


@dataclass(frozen=True)
class Model:
    kind: str
    levels: tuple[int, ...]  # mesh divisions, coarse to fine
    element: str
    values: dict[str, float]  # fixed value per named boundary
    coefficient: float  # c in -div(c grad u) = s
    source: float  # s


def _numbers(data: object, what: str) -> dict[str, float]:
    if not isinstance(data, dict):
        raise InputError(f"model.{what} must be a table of numbers")
    try:
        return {str(k): float(v) for k, v in data.items()}
    except (TypeError, ValueError) as exc:
        raise InputError(f"model.{what} must hold numbers: {exc}") from exc


def _levels(raw: object) -> tuple[int, ...]:
    if not isinstance(raw, list) or not all(isinstance(n, int) and n >= 1 for n in raw):
        raise InputError("model.levels must be a list of positive whole numbers")
    if list(raw) != sorted(set(raw)):
        raise InputError("model.levels must go strictly from coarse to fine")
    return tuple(raw)


def load(path: Path) -> Model:
    try:
        data = tomllib.loads(path.read_text("utf-8"))["model"]
        material = _numbers(data["material"], "material")
        model = Model(
            kind=str(data["case"]),
            levels=_levels(data["levels"]),
            element=str(data.get("element", "P1")),
            values=_numbers(data["values"], "values"),
            coefficient=material["c"],
            source=material.get("s", 0.0),
        )
    except (OSError, KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise InputError(f"model unreadable: {exc}") from exc
    if model.element not in ELEMENTS:
        raise InputError(f"model.element must be one of {ELEMENTS}")
    if model.coefficient <= 0:
        raise InputError("model.material.c must be positive")
    return model
