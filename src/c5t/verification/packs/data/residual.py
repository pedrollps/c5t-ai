"""Residual of measured data against a model, signal by signal."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from c5t.verification.packs.data import free_run, structure
from c5t.verification.packs.data.criteria import ResidualRule
from c5t.verification.packs.data.dataset import DataSet
from c5t.verification.packs.data.models import Model
from c5t.verification.packs.data.result import InputError
from c5t.verification.packs.data.units import convert


@dataclass(frozen=True)
class ResidualReport:
    ok: bool
    signals: dict[str, dict[str, Any]]

    def failures(self) -> list[str]:
        return [name for name, s in self.signals.items() if not s["ok"]]

    def suspects(self) -> list[str]:
        """Signals whose leftover error follows a pattern (see structure.py), with why."""
        return [
            f"{name}: {'; '.join(s['structure']['reasons'])}"
            for name, s in self.signals.items()
            if s.get("structure", {}).get("suspect")
        ]

    def worst_ratio(self) -> float:
        """Largest rms / rms_tol over the signals (above 1 = outside tolerance)."""
        return max(s["rms"] / s["rms_tol"] for s in self.signals.values())


def check_residuals(
    data: DataSet,
    model: Model,
    rules: tuple[ResidualRule, ...],
    shape: dict[str, Any] | None = None,
) -> ResidualReport:
    """Each rule's residual; with ``shape`` ({"inputs": [...], "noise_window_s": [t0, t1]})
    each signal also gets the structure test of structure.py."""
    if not rules:
        raise InputError("criteria have no [[residual]] rule")
    if len({r.signal for r in rules}) != len(rules):
        raise InputError("duplicate residual signal")
    signals = {rule.signal: _one(data, model, rule, shape) for rule in rules}
    return ResidualReport(all(s["ok"] for s in signals.values()), signals)


def _inputs(data, times, names):
    inputs = {}
    for name in names:
        t_in, x = data.series(str(name))
        _samples(t_in, x)
        # A slower sampled channel may hold its last value until its next tick.
        period = float(np.median(np.diff(t_in))) if t_in.size > 1 else 0.0
        end = t_in[-1] + period
        if t_in[0] > times[0] or (times[-1] > t_in[-1] and times[-1] >= end):
            raise InputError(f"{name} does not cover the residual interval")
        inputs[str(name)] = np.interp(times, t_in, np.asarray(x, dtype=float))
    return inputs


def _structure(
    data: DataSet, times: np.ndarray, residual: np.ndarray, measured: np.ndarray, shape: dict
) -> dict[str, Any]:
    names = shape.get("inputs") or []
    if not isinstance(names, list) or not names:
        raise InputError("structure.inputs must list at least one input signal")
    inputs = _inputs(data, times, names)
    window = shape.get("noise_window_s")
    noise = None
    if window is not None:
        t0, t1 = (float(v) for v in window)
        noise = measured[(times >= t0) & (times <= t1)]
        if noise.size < 20:
            raise InputError("structure.noise_window_s holds fewer than 20 samples")
    if shape.get("free_run"):
        return free_run.diagnose(
            times,
            residual,
            inputs,
            measured - residual,
            noise,
            shape.get("resonance_hz"),
            shape.get("task"),
        )
    return structure.assess(times, residual, inputs, noise)


def _samples(times, values):
    if times.ndim != 1 or not times.size or np.shape(values) != times.shape:
        raise InputError("expected one value per sample")
    if not np.isfinite(times).all() or not np.isfinite(values).all() or np.any(np.diff(times) <= 0):
        raise InputError("expected finite samples with increasing times")


def _one(
    data: DataSet, model: Model, rule: ResidualRule, shape: dict[str, Any] | None = None
) -> dict[str, Any]:
    times, raw = data.series(rule.signal)
    measured = convert(raw, data.units.get(rule.signal, "1"), rule.unit)
    _samples(times, measured)
    if rule.model_output not in model.units:
        raise InputError(f"model has no output {rule.model_output!r}")
    predicted = convert(
        model.evaluate(rule.model_output, times), model.units[rule.model_output], rule.unit
    )
    _samples(times, predicted)
    out = summarize(times, measured - predicted, measured, rule)
    if shape:
        out["structure"] = _structure(data, times, measured - predicted, measured, shape)
    return out


def summarize(
    times: np.ndarray, residual: np.ndarray, measured: np.ndarray, rule: ResidualRule
) -> dict[str, Any]:
    rms = float(np.sqrt(np.mean(residual**2)))
    worst = int(np.argmax(np.abs(residual)))
    max_abs = float(abs(residual[worst]))
    span = float(np.ptp(measured))
    ok = rms <= rule.rms_tol and (rule.max_abs_tol is None or max_abs <= rule.max_abs_tol)
    return {
        "ok": bool(ok),
        "unit": rule.unit,
        "model_output": rule.model_output,
        "samples": int(residual.size),
        "rms": rms,
        "rms_tol": rule.rms_tol,
        "max_abs": max_abs,
        "max_abs_tol": rule.max_abs_tol,
        "max_abs_at_s": float(times[worst]),
        "bias": float(np.mean(residual)),
        "nrmse": rms / span if span > 0 else None,
    }
