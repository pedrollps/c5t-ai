"""``c5t-check``: run one registered pack check on a JSON input, print one JSON verdict.

The bridge between the packs and the core verifier. A pack registers each check
under the entry-point group ``c5t.checks`` (name = check id, target = the
``check_*`` function), so this module never imports phys or control: it looks the
id up at run time and calls the target with the input object as keyword
arguments, through :func:`~c5t.verification.packs.common.runner.run_check`.

Output is one line of JSON on stdout with the keys ``value``, ``unit``,
``status``, ``evidence``, ``reason`` and ``tool_version`` (the registering
distribution's version, ``null`` when unknown). An unknown id, an unreadable or
non-object input, and any exception inside the check all print an
``INDETERMINATE`` verdict, never a traceback.

On a ``PASS`` or ``FAIL`` the core verifier reads ``value`` (a finite number, not
a bool) and ``unit`` (a string equal to its criterion's), so the bridge fills
them per check (see ``_UNITS``): a yes/no check reports ``1`` (holds) or ``0``
with unit ``"bool"``; a count or order reports unit ``"1"`` (dimensionless); a
same-unit check (no Pint, so it cannot know the unit of its numbers) reports the
unit the input names under the reserved key ``"unit"``, which the bridge removes
before calling the check. No verdict means no value: those stay ``null``.

Two PASS paths keep ``value: null`` on purpose, so the core reads them as
INDETERMINATE: ``control.gain_margin`` / ``control.phase_margin`` when the margin
is infinite (no crossover; ``evidence.infinite_*_margin`` is true). JSON has no
infinity and any finite stand-in could be misread against a threshold, and a
``"bool"`` there would only trade value_invalid for unit_mismatch against a
dB/deg criterion. ``numerics.convergence`` with ``regime="non_smooth"`` claims no
order, only that the error falls at each refinement, so it reports that as
``"bool"``; the smooth regime reports the observed order with unit ``"1"``.

Exit codes: 0 PASS, 1 FAIL, 2 usage error (argparse, no JSON printed),
3 no verdict (INDETERMINATE or SKIPPED).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

from .contract import OracleResult, Status
from .runner import run_check

__all__ = ["ENTRY_POINT_GROUP", "EXIT_FAIL", "EXIT_INDETERMINATE", "EXIT_OK", "main"]

ENTRY_POINT_GROUP = "c5t.checks"
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_INDETERMINATE = 3

_OUTPUT_KEYS = ("value", "unit", "status", "evidence", "reason")

#: Unit of each check's ``value`` on a PASS/FAIL. ``None``: the number is in the
#: caller's own unit, named by the input's ``"unit"``. Checks missing here
#: (control.gain_margin, phase_margin, lyapunov_lmi, rank) set value and unit themselves;
#: an infinite margin PASSes with value None (see the module docstring).
_UNITS: dict[str, str | None] = {
    "units.dimensions": "bool",
    "equations.equivalent": "bool",
    "equations.spec": "bool",
    "equations.limits": "bool",
    "equations.two_derivations": "bool",
    "provenance.origin": "bool",
    "kat.phys": "bool",
    "numerics.well_posed": "bool",
    "control.cbf": "bool",
    "control.interlock": "bool",
    "control.lyapunov_discrete": "bool",
    "numerics.bitwise": "1",  # number of differing samples
    "numerics.convergence": "1",  # observed order of accuracy
    "energy.balance": None,
    "energy.power_balance": None,
    "exact.arithmetic": None,
    "exact.heat_mode": None,
    "exact.mms_heat_source": None,
    "exact.msd": None,
    "exact.rc": None,
    "numerics.lipschitz": None,
    "control.kalman_parity": None,
    "control.stl": None,
}


class _InputError(Exception):
    """The input could not become keyword arguments; ``code`` is the reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _installed_registry() -> dict[str, EntryPoint]:
    return {ep.name: ep for ep in entry_points(group=ENTRY_POINT_GROUP)}


def _read_input(source: str) -> dict[str, object]:
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise _InputError("input_unreadable", str(exc)) from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _InputError("input_invalid_json", str(exc)) from exc
    if not isinstance(payload, dict):
        raise _InputError("input_not_object", f"top level is {type(payload).__name__}")
    return payload


def _no_verdict(check_id: str, code: str, message: str) -> OracleResult:
    return OracleResult(
        check=check_id.strip() or "c5t-check",
        status=Status.INDETERMINATE,
        evidence={"error": code, "message": message},
        reason=f"{code}: {message}",
    )


def _with_result_unit(result, unit):
    if not unit or result.status not in (Status.PASS, Status.FAIL):
        return result
    if unit == "bool":
        return replace(result, value=int(result.status is Status.PASS), unit=unit)
    return replace(result, unit=unit)


def _evaluate(check_id: str, source: str, registry: Mapping[str, EntryPoint]) -> OracleResult:
    entry = registry.get(check_id)
    if entry is None:
        return _no_verdict(check_id, "unknown_check", f"{check_id!r} is not in {ENTRY_POINT_GROUP}")
    try:
        payload = _read_input(source)
    except _InputError as exc:
        return _no_verdict(check_id, exc.code, str(exc))
    unit = _UNITS.get(check_id, "")
    if check_id == "numerics.convergence" and payload.get("regime") == "non_smooth":
        unit = "bool"  # no order is claimed, only "error falls at each refinement"
    if unit is None:
        declared = payload.pop("unit", None)
        if not isinstance(declared, str | None) or (declared is not None and not declared.strip()):
            return _no_verdict(check_id, "input_unit_invalid", "'unit' must be a non-empty string")
        unit = declared
    # Loading inside run_check: a target that fails to import is INDETERMINATE too.
    result = run_check(check_id, lambda: entry.load()(**payload))
    return _with_result_unit(result, unit)


def _tool_version(entry: EntryPoint | None) -> str | None:
    dist = getattr(entry, "dist", None)
    return None if dist is None else dist.version


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="c5t-check",
        description="Run one check registered under the 'c5t.checks' entry-point group.",
        epilog="Exit: 0 PASS, 1 FAIL, 2 usage error, 3 INDETERMINATE or SKIPPED.",
    )
    parser.add_argument("check_id", help="registered check id, e.g. units.dimensions")
    parser.add_argument(
        "--input",
        required=True,
        metavar="PATH",
        help="UTF-8 JSON file holding one object of keyword arguments; '-' reads stdin",
    )
    return parser


def main(
    argv: Sequence[str] | None = None, registry: Mapping[str, EntryPoint] | None = None
) -> int:
    """Run the CLI; ``registry`` maps check id -> entry point (default: installed ones)."""
    args = _parser().parse_args(argv)
    registry = _installed_registry() if registry is None else registry
    result = _evaluate(args.check_id, args.input, registry)
    out = {key: result.to_dict()[key] for key in _OUTPUT_KEYS}
    out["tool_version"] = _tool_version(registry.get(args.check_id))
    print(json.dumps(out, sort_keys=True, allow_nan=False))
    return {Status.PASS: EXIT_OK, Status.FAIL: EXIT_FAIL}.get(result.status, EXIT_INDETERMINATE)


if __name__ == "__main__":
    sys.exit(main())
