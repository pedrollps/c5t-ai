"""Diagnose transformed free-run errors and attribute squared error to operating regimes."""

import numpy as np

from c5t.verification.packs.data import structure


def _regimes(t, u, y, resonance_hz):
    v = np.gradient(y, t)
    a = abs(np.gradient(v, t))
    rate = abs(np.gradient(u, t))
    speed = abs(v)
    low, high = np.quantile(y, [0.1, 0.9])
    small, large = np.quantile(abs(y), [0.1, 0.9])
    steady, high_accel = np.quantile(a, [0.2, 0.9])
    moving = speed > np.quantile(speed, 0.1)
    masks = {
        "near_zero": (~moving, "stiction or deadzone", "smooth Coulomb friction"),
        "reversal": (np.r_[False, v[1:] * v[:-1] < 0], "friction", "Stribeck term"),
        "constant_speed": (moving & (a <= steady), "drag", "viscous damping"),
        "high_acceleration": (a >= high_accel, "inertia", "effective mass"),
        "filling": (v > 0, "inflow efficiency", "pump gain"),
        "draining": (v < 0, "gravity discharge", "orifice coefficient"),
        "high_level": (y >= high, "possible overflow", "overflow outlet"),
        "near_empty": (y <= low, "outlet deadzone", "minimum drain level"),
        "high_amplitude": (
            abs(y) >= large,
            "nonlinear damping",
            "quadratic drag",
        ),
        "low_amplitude": (abs(y) <= small, "bias", "sensor offset"),
        "peak_input": (abs(u) >= np.quantile(abs(u), 0.9), "saturation", "soft limiter"),
        "fast_input": (rate >= np.quantile(rate, 0.9), "hysteresis", "input lag"),
    }
    if resonance_hz is not None:
        dt = np.diff(t)
        if not np.allclose(dt, dt[0]) or not 0 < resonance_hz < 0.5 / dt[0]:
            raise ValueError("need uniform sampling and a resolved resonance")
        freq = np.fft.rfftfreq(len(t), dt[0])
        band = abs(freq - resonance_hz) <= max(freq[1], 0.1 * resonance_hz)
        amp = abs(np.fft.irfft(np.fft.rfft(y - y.mean()) * band, n=len(t)))
        masks["near_resonance"] = (amp >= np.quantile(amp, 0.9), "resonant gain", "damping ratio")
    return masks


REGIMES = {
    "emps": {"near_zero", "reversal", "constant_speed", "high_acceleration"},
    "tanks": {"filling", "draining", "high_level", "near_empty"},
    "silverbox": {"high_amplitude", "low_amplitude", "near_resonance"},
}


def _tanks(rows, t, y, error):
    """Rank hypotheses from excess error per sample, without changing any verdict."""
    terms = {
        "high_level": "test a smooth overflow bypass above a fitted upper level",
        "near_empty": "test an outlet threshold before square-root discharge",
        "peak_input": "test pump saturation with a smooth input limit",
        "filling": "test a separate pump efficiency coefficient",
        "draining": "test a separate gravity discharge coefficient times sqrt(max(h,0))",
    }
    rate = np.gradient(y, t)
    up, down = rate > 0, rate < 0
    hints = []
    for row in rows:
        key, fraction = row["regime"], row["sample_fraction"]
        if key in terms and 0 < fraction < row["share"] and fraction * len(y) >= 5:
            hints.append(
                dict(
                    input=row["input"],
                    regime=key,
                    test=terms[key],
                    relative_mse=row["share"] / fraction,
                )
            )
    return {
        "ranked": sorted(hints, key=lambda r: r["relative_mse"], reverse=True),
        "rise_minus_fall_error": float(error[up].mean() - error[down].mean())
        if min(up.sum(), down.sum()) >= 5
        else None,
        "requires_block_validation": True,
    }


def attribution(t, e, inputs, y, resonance_hz, task, trend_coefficients=None):
    power = e**2
    total = float(power.sum()) or 1.0
    slope, offset = (
        np.polyfit(t - t.mean(), e, 1) if trend_coefficients is None else trend_coefficients
    )
    rows = []
    for name, u in inputs.items():
        for key, (mask, cause, term) in _regimes(t, u, y, resonance_hz).items():
            if task in REGIMES and key not in REGIMES[task] | {"peak_input", "fast_input"}:
                continue
            rows.append(
                {
                    "input": name,
                    "regime": key,
                    "physics": cause,
                    "test": term,
                    "sample_fraction": float(mask.mean()),
                    "share": float(power[mask].sum() / total),
                }
            )
    return {
        **({"tank_hypotheses": _tanks(rows, t, y, e)} if task == "tanks" else {}),
        "regimes": rows,
        "overlapping": True,
        "resonance_hz": resonance_hz,
        "offset": {
            "value": float(offset),
            "physics": "initial state or sensor bias",
            "share": float(len(e) * offset**2 / total),
        },
        "slope": {
            "value": float(slope),
            "physics": "drift or initial velocity",
            "share": float(np.sum((slope * (t - t.mean())) ** 2) / total),
        },
    }


def _reference(error, inputs):
    """Estimate coloured noise only in relatively quiet parts of the training excitation."""
    size = len(error) // 16
    if size < 64 or not inputs:
        return error, "whole_detrended"
    variation = np.zeros(16)
    for x in inputs.values():
        windows = x[: size * 16].reshape(16, size)
        variation = np.maximum(variation, np.ptp(windows, axis=1) / (np.ptp(x) or 1.0))
    quiet = np.argsort(variation, kind="stable")[:4]
    if variation[quiet[-1]] > 0.1:
        return error, "whole_detrended"
    segments = error[: size * 16].reshape(16, size)[quiet]
    reference = (segments - segments.mean(axis=1, keepdims=True)).ravel()
    if structure.corr_length(reference) >= size // 4:
        return error, "whole_detrended"
    return reference, "low_drive_variation"


def diagnose(t, e, inputs, y, noise=None, resonance_hz=None, task=None):
    if len(t) < 10 or not (np.diff(t) > 0).all():
        raise ValueError("need ten or more increasing samples")
    coeff = np.polyfit(t - t.mean(), e, 1)
    trend = np.polyval(coeff, t - t.mean())
    detrended = e - trend
    ref, origin = (noise, "provided") if noise is not None else _reference(detrended, inputs)
    tests = {
        "difference": structure.assess(
            t[1:], np.diff(e), {k: x[1:] for k, x in inputs.items()}, np.diff(ref), alpha=0.0001
        ),
        "detrended": structure.assess(t, detrended, inputs, ref, alpha=0.0001),
    }
    reasons = [f"{key}: {r}" for key, row in tests.items() for r in row["reasons"]]
    return {
        "suspect": bool(reasons),
        "reasons": reasons,
        "transforms": tests,
        "noise_reference": origin,
        "attribution": attribution(t, e, inputs, y, resonance_hz, task, coeff),
    }
