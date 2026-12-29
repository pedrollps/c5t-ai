"""The criteria file (TOML): schema per table, physical limits, residual tolerances.

In c5t these criteria live in Base B and are locked by hash. Here the file is read
as given and its hash is compared with ``locks`` in the check input.

Layout::

    [data]
    provenance = "SYNTHETIC"          # or "MEASURED"

    [schema.MOTOR_STATUS]
    signals = ["speed", "current"]
    min_rows = 400
    max_dt = 0.002                    # s, largest allowed gap between samples

    [limits.speed]
    unit = "rad/s"
    min = -10.0
    max = 400.0
    max_rate = 20000.0                # unit per second, optional

    [[residual]]
    signal = "speed"
    unit = "rad/s"
    model_output = "omega"
    rms_tol = 1.0
    max_abs_tol = 5.0                 # optional
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from c5t.verification.packs.data.result import InputError


@dataclass(frozen=True)
class TableSchema:
    table: str
    signals: tuple[str, ...]
    min_rows: int = 1
    max_dt: float | None = None


@dataclass(frozen=True)
class Limit:
    signal: str
    unit: str
    min: float | None = None
    max: float | None = None
    max_rate: float | None = None


@dataclass(frozen=True)
class ResidualRule:
    signal: str
    unit: str
    model_output: str
    rms_tol: float
    max_abs_tol: float | None = None


@dataclass(frozen=True)
class Criteria:
    provenance: str
    schemas: tuple[TableSchema, ...]
    limits: tuple[Limit, ...]
    residuals: tuple[ResidualRule, ...]


def load_criteria(path: Path) -> Criteria:
    try:
        raw = tomllib.loads(path.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise InputError(f"cannot read criteria: {exc}") from exc
    return parse_criteria(raw)


def parse_criteria(raw: Mapping[str, Any]) -> Criteria:
    data = _table(raw, "data")
    return Criteria(
        provenance=str(data.get("provenance", "UNKNOWN")).upper(),
        schemas=tuple(_schema(n, v) for n, v in sorted(_table(raw, "schema").items())),
        limits=tuple(_limit(n, v) for n, v in sorted(_table(raw, "limits").items())),
        residuals=tuple(_residual(v) for v in _list(raw, "residual")),
    )


def _table(raw: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = raw.get(key, {})
    if not isinstance(value, Mapping):
        raise InputError(f"criteria [{key}] must be a table")
    return value


def _list(raw: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, Mapping) for v in value):
        raise InputError(f"criteria [[{key}]] must be a list of tables")
    return value


def _schema(name: str, raw: Any) -> TableSchema:
    if not isinstance(raw, Mapping):
        raise InputError(f"criteria [schema.{name}] must be a table")
    signals = raw.get("signals")
    if not isinstance(signals, list) or not signals:
        raise InputError(f"criteria [schema.{name}] needs a non-empty signals list")
    min_rows = raw.get("min_rows", 1)
    if type(min_rows) is not int or min_rows < 1:
        raise InputError(f"criteria [schema.{name}] min_rows must be a positive integer")
    return TableSchema(
        name, tuple(str(s) for s in signals), min_rows, _number(raw, "max_dt", positive=True)
    )


def _limit(signal: str, raw: Any) -> Limit:
    if not isinstance(raw, Mapping) or not isinstance(raw.get("unit"), str):
        raise InputError(f"criteria [limits.{signal}] needs a unit")
    limit = Limit(
        signal,
        raw["unit"],
        _number(raw, "min"),
        _number(raw, "max"),
        _number(raw, "max_rate", positive=True),
    )
    if limit.min is None and limit.max is None and limit.max_rate is None:
        raise InputError(f"criteria [limits.{signal}] has no bound")
    if limit.min is not None and limit.max is not None and limit.min > limit.max:
        raise InputError(f"criteria [limits.{signal}] has min > max")
    return limit


def _residual(raw: Mapping[str, Any]) -> ResidualRule:
    for key in ("signal", "unit", "model_output"):
        if not isinstance(raw.get(key), str):
            raise InputError(f"criteria [[residual]] needs {key}")
    rms_tol = _number(raw, "rms_tol", positive=True)
    if rms_tol is None:
        raise InputError("criteria [[residual]] needs rms_tol")
    return ResidualRule(
        raw["signal"],
        raw["unit"],
        raw["model_output"],
        rms_tol,
        _number(raw, "max_abs_tol", positive=True),
    )


def _number(raw: Mapping[str, Any], key: str, positive: bool = False) -> float | None:
    value = raw.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise InputError(f"criteria {key} must be a finite number")
    if positive and value <= 0:
        raise InputError(f"criteria {key} must be positive")
    return float(value)
