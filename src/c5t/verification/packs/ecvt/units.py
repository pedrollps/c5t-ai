"""ecvt.units: every parameter in hardware.toml has a unit Pint knows, the right kind, and a source.

A unit Pint can't read, or of the wrong kind (a time given in metres), is FAIL. A parameter with
no source is INDETERMINATE: the number may be right, but nothing says where it came from.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from c5t.core.locked import mismatch, sha256_file

from .result import CheckResult, Status, ToolMissingError


def registry():
    try:
        import pint  # noqa: PLC0415 - optional, only this check needs it
    except ImportError as exc:
        raise ToolMissingError("tool_missing: Pint is not installed") from exc
    return pint.UnitRegistry(), pint


def _problem(ureg, pint, name: str, param: dict) -> str:
    try:
        unit = ureg.Unit(str(param.get("unit", "")) or "dimensionless")
    except (pint.errors.UndefinedUnitError, ValueError, AttributeError, TypeError):
        return f"{name}: unit {param.get('unit')!r} is not a unit Pint knows"
    want = param.get("dimension")
    if want:
        try:
            ok = unit.dimensionality == ureg.get_dimensionality(want)
        except (pint.errors.UndefinedUnitError, ValueError, KeyError):
            return f"{name}: dimension {want!r} is unknown"
        if not ok:
            return f"{name}: {param.get('unit')} is {unit.dimensionality}, not {want}"
    return ""


def check_units(data: dict, base: Path) -> CheckResult:
    path = base / data["hardware"]
    evidence: dict = {"hardware": data["hardware"]}
    locked = data.get("hardware_sha256", "")
    if locked and mismatch(path, locked):
        return CheckResult(None, "", Status.FAIL, evidence, mismatch(path, locked))
    try:
        ureg, pint = registry()
    except ToolMissingError as exc:
        return CheckResult(None, "", Status.SKIPPED, evidence, str(exc))
    params = tomllib.loads(path.read_text("utf-8")).get("param", {})
    evidence["hardware_sha256"] = sha256_file(path)
    bad = [p for n, v in params.items() if (p := _problem(ureg, pint, n, v))]
    unsourced = sorted(n for n, v in params.items() if not str(v.get("source", "")).strip())
    evidence.update(checked=len(params), bad_units=bad, no_source=unsourced)
    if bad:
        return CheckResult(len(params), "parameters", Status.FAIL, evidence, "; ".join(bad))
    if unsourced:
        why = "no source for: " + ", ".join(unsourced)
        return CheckResult(len(params), "parameters", Status.INDETERMINATE, evidence, why)
    evidence["reference"] = "sources named in " + data["hardware"]
    why = f"{len(params)} parameters: units and kinds right, each with a source"
    return CheckResult(len(params), "parameters", Status.PASS, evidence, why)
