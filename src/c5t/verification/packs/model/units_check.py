"""model.units: every parameter the model runs with equals its locked Base B value (Pint)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from c5t.verification.packs.model.locked import convert, to_model_units
from c5t.verification.packs.model.outcome import input_error, result, run_error
from c5t.verification.packs.model.result import CheckResult, ModelRunError, Status, ToolMissingError
from c5t.verification.packs.model.runner import Context, default_context, execute, parse_request

REL = 1e-9


def check_units(data: Mapping[str, Any], ctx: Context | None = None) -> CheckResult:
    """Run the model once and compare each parameter it used with the locked value."""
    ctx = ctx or default_context()
    try:
        req = parse_request(data)
        locked_raw = dict(data["locked"])
        run = execute(req, req.settings, ctx)
        units = run.meta.param_units
        for name, unit in units.items():
            convert(1.0, unit, unit, name)  # every declared unit must be a real unit
        locked = to_model_units(locked_raw, units)
    except (KeyError, ValueError, TypeError) as exc:
        return input_error(exc)
    except (ToolMissingError, ModelRunError) as exc:
        return run_error(exc, bool(data.get("optional", False)))
    return _judge(run.meta.params, units, locked, locked_raw)


def _judge(
    used: Mapping[str, float],
    units: Mapping[str, str],
    locked: Mapping[str, float],
    locked_raw: Mapping[str, Any],
) -> CheckResult:
    wrong = {}
    for name, value in locked.items():
        if abs(used[name] - value) > REL * max(abs(value), 1e-300):
            wrong[name] = {
                "model": used[name],
                "locked": value,
                "unit": units[name],
                "locked_as": locked_raw[name],
                "ratio": used[name] / value if value else None,
            }
    unlocked = sorted(set(used) - set(locked))
    evidence = {
        "reference": "locked parameters (Base B), converted with Pint",
        "checked": sorted(locked),
        "wrong": wrong,
        "unlocked": unlocked,
    }
    if wrong:
        names = ", ".join(sorted(wrong))
        return result(
            float(len(wrong)),
            "parameters",
            Status.FAIL,
            evidence,
            f"model parameter differs from its locked value: {names}",
        )
    if unlocked:
        return result(
            0.0,
            "parameters",
            Status.INDETERMINATE,
            evidence,
            f"parameters with no locked value: {', '.join(unlocked)}",
        )
    return result(
        0.0,
        "parameters",
        Status.PASS,
        evidence,
        "every parameter equals its locked value in the model's units",
    )
