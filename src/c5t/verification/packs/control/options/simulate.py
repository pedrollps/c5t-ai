"""Builds the closed loop for one option and reads its step response with python-control."""

from __future__ import annotations

import math

from .result import ToolMissingError


def _control():
    try:
        import control  # noqa: PLC0415 - optional at import time so the CLI loads without it
    except ImportError as exc:
        raise ToolMissingError("tool_missing: python-control is not installed") from exc
    return control


def system(plant: dict, option: float):
    """The closed loop: standard second order (option = zeta) or K*G/(1+K*G) (option = K)."""
    ct = _control()
    if plant["kind"] == "second_order":
        wn = float(plant["wn"])
        return ct.tf([wn * wn], [1.0, 2.0 * option * wn, wn * wn])
    if plant["kind"] == "unity_feedback":
        g = ct.tf(plant["num"], plant["den"])
        return ct.feedback(option * g, 1)
    raise ValueError(f"unknown plant kind {plant['kind']!r}")


def metrics(sys) -> dict:
    """Overshoot (%), 2% settling time (s), rise time (s), final value; stable or not."""
    ct = _control()
    poles = ct.poles(sys)
    stable = bool(all(p.real < 0 for p in poles))
    out = {"stable": stable, "poles": [[float(p.real), float(p.imag)] for p in poles]}
    if not stable:
        return out
    info = ct.step_info(sys, SettlingTimeThreshold=0.02)
    out.update(
        overshoot_pct=float(info["Overshoot"]),
        settling_time_s=float(info["SettlingTime"]),
        rise_time_s=float(info["RiseTime"]),
        final_value=float(info["SteadyStateValue"]),
    )
    out["finite"] = all(math.isfinite(v) for k, v in out.items() if isinstance(v, float))
    return out


def dc_gain(plant: dict) -> float:
    return float(_control().dcgain(_control().tf(plant["num"], plant["den"])))


def step_series(
    systems: dict[str, object], end_s: float, points: int = 400
) -> dict[str, list[float]]:
    """Step responses of several stable systems on one time grid, for traces and notebooks."""
    ct = _control()
    import numpy as np  # noqa: PLC0415 - comes with python-control

    times = np.linspace(0.0, end_s, points)
    out: dict[str, list[float]] = {"t": [float(t) for t in times]}
    for name, sys in systems.items():
        _t, y = ct.step_response(sys, T=times)
        out[name] = [float(v) for v in np.ravel(y)]
    return out
