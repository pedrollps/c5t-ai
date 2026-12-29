"""Where the model side of a residual comes from.

- ``{"kind": "dcm_step", "params": {...}}``: the closed-form DC motor in ``dcm``;
- ``{"kind": "sim_result", "file": "run.json"}``: a run saved by the model pack
  (``SimResult.to_dict()``: ``time``, ``series``, ``units``, ``meta``), linearly
  interpolated onto the data's time stamps.

The model is what is being judged; the measured data is the reference.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from c5t.verification.packs.data import dcm
from c5t.verification.packs.data.hashing import sha256_bytes, sha256_file
from c5t.verification.packs.data.result import InputError
from c5t.verification.packs.data.sources import resolve


@dataclass(frozen=True)
class Model:
    """A model that can be evaluated at any time stamps inside its range."""

    name: str
    units: dict[str, str]
    evaluate: Callable[[str, np.ndarray], np.ndarray]
    meta: dict[str, Any] = field(default_factory=dict)


def load_model(spec: Any, base: Path) -> Model:
    if not isinstance(spec, Mapping):
        raise InputError("model must be an object with a kind")
    kind = spec.get("kind")
    if kind == "dcm_step":
        return _dcm_model(spec)
    if kind == "sim_result":
        return _sim_result_model(spec, base)
    raise InputError(f"unknown model kind {kind!r}; known: ['dcm_step', 'sim_result']")


def _dcm_model(spec: Mapping[str, Any]) -> Model:
    raw = spec.get("params")
    if not isinstance(raw, Mapping):
        raise InputError("model.params must be an object")
    params = dcm.MotorParams.from_mapping(raw)
    canonical = json.dumps({k: float(v) for k, v in raw.items()}, sort_keys=True)

    def evaluate(output: str, times: np.ndarray) -> np.ndarray:
        series = dcm.step_response(params, times)
        if output not in series:
            raise InputError(f"dcm_step has no output {output!r} ({sorted(series)})")
        return series[output]

    meta = {
        "kind": "dcm_step",
        "params": dict(raw),
        "param_units": dcm.PARAM_UNITS,
        "params_hash": sha256_bytes(canonical.encode()),
    }
    return Model("dcm_step", dict(dcm.OUTPUT_UNITS), evaluate, meta)


def _validate_series(time: np.ndarray, series: dict[str, np.ndarray]) -> None:
    if time.ndim != 1 or not np.isfinite(time).all():
        raise InputError("sim result time must be a finite vector")
    if time.size < 2 or np.any(np.diff(time) <= 0):
        raise InputError("sim result time must be strictly increasing with 2+ points")

    for name, values in series.items():
        if values.shape != time.shape or not np.isfinite(values).all():
            raise InputError(f"sim result {name!r} has invalid length or non-finite values")


def _sim_result_model(spec: Mapping[str, Any], base: Path) -> Model:
    path = resolve(base, spec.get("file"), "model.file")
    try:
        raw = json.loads(path.read_text("utf-8"))
        time = np.asarray(raw["time"], dtype=float)
        series = {str(k): np.asarray(v, dtype=float) for k, v in raw["series"].items()}
        units = {str(k): str(v) for k, v in raw["units"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InputError(f"cannot read sim result: {exc}") from exc
    _validate_series(time, series)

    def evaluate(output: str, times: np.ndarray) -> np.ndarray:
        if output not in series:
            raise InputError(f"sim result has no output {output!r} ({sorted(series)})")
        if times.min() < time[0] or times.max() > time[-1]:
            raise InputError("data time stamps fall outside the sim result's time range")
        return np.interp(times, time, series[output])

    meta = {
        "kind": "sim_result",
        "file": path.name,
        "sha256": sha256_file(path),
        "sim_meta": raw.get("meta", {}),
    }
    return Model(str(raw.get("meta", {}).get("model_name", path.stem)), units, evaluate, meta)
