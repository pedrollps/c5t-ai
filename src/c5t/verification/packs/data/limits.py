"""Physical limits: each signal inside [min, max] and its rate of change bounded."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from c5t.verification.packs.data.criteria import Limit
from c5t.verification.packs.data.dataset import DataSet
from c5t.verification.packs.data.result import InputError
from c5t.verification.packs.data.units import convert, rate_unit


@dataclass(frozen=True)
class LimitReport:
    ok: bool
    signals: dict[str, dict[str, Any]]

    def failures(self) -> list[str]:
        return [name for name, s in self.signals.items() if not s["ok"]]

    def worst_margin(self) -> float | None:
        """Smallest margin over all limits, as a fraction of each limit (negative = broken)."""
        margins = [
            s["worst_margin"] for s in self.signals.values() if s["worst_margin"] is not None
        ]
        return min(margins) if margins else None


def check_limits(data: DataSet, limits: tuple[Limit, ...]) -> LimitReport:
    if not limits or len({item.signal for item in limits}) != len(limits):
        raise InputError("expected one limit per signal and at least one signal")
    signals = {limit.signal: _check_one(data, limit) for limit in limits}
    return LimitReport(all(s["ok"] for s in signals.values()), signals)


def _validate(times, values, limit):
    if not values.size or not np.isfinite(values).all() or not np.isfinite(times).all():
        raise InputError("limits need finite samples and times")
    if limit.max_rate is not None and (values.size < 2 or not limit.max_rate > 0):
        raise InputError("a rate needs two samples and a positive limit")


def _check_one(data: DataSet, limit: Limit) -> dict[str, Any]:
    times, raw = data.series(limit.signal)
    values = convert(raw, data.units.get(limit.signal, "1"), limit.unit)
    _validate(times, values, limit)
    found = [
        _bound(times, values, limit.min, "min", limit.unit),
        _bound(times, values, limit.max, "max", limit.unit),
        _rate(times, values, limit.max_rate, rate_unit(limit.unit)),
    ]
    found = [f for f in found if f is not None]
    if not found or not all(np.isfinite(f["limit"]) for f in found):
        raise InputError("expected finite bounds")
    margins = [f["margin"] for f in found]
    return {
        "ok": all(f["ok"] for f in found),
        "unit": limit.unit,
        "checks": found,
        "worst_margin": min(margins) if margins else None,
    }


def _bound(
    times: np.ndarray, values: np.ndarray, bound: float | None, kind: str, unit: str
) -> dict[str, Any] | None:
    if bound is None:
        return None
    excess = (bound - values) if kind == "min" else (values - bound)
    worst = int(np.argmax(excess))
    margin = -float(excess[worst]) / max(abs(bound), 1e-12)
    return {
        "kind": kind,
        "limit": bound,
        "unit": unit,
        "ok": bool(excess[worst] <= 0),
        "worst_value": float(values[worst]),
        "at_time_s": float(times[worst]),
        "violations": int(np.count_nonzero(excess > 0)),
        "margin": margin,
    }


def _rate(
    times: np.ndarray, values: np.ndarray, max_rate: float | None, unit: str
) -> dict[str, Any] | None:
    if max_rate is None or values.size < 2:
        return None
    dt = np.diff(times)
    rates = np.abs(np.diff(values) / np.where(dt > 0, dt, np.nan))
    rates = np.nan_to_num(rates, nan=np.inf)
    worst = int(np.argmax(rates))
    return {
        "kind": "max_rate",
        "limit": max_rate,
        "unit": unit,
        "ok": bool(rates[worst] <= max_rate),
        "worst_value": float(rates[worst]),
        "at_time_s": float(times[worst + 1]),
        "violations": int(np.count_nonzero(rates > max_rate)),
        "margin": (max_rate - float(rates[worst])) / max_rate,
    }
