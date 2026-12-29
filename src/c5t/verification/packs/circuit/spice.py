"""circuit.spice_meas: runs a locked netlist in ngspice batch mode and checks its .meas values.

Input: {"netlist": "rc.cir", "netlist_sha256": "...", "reference": "where the numbers come from",
"expect": {"name": {"value": 2.5, "rel_tol": 0.01, "abs_tol": 0, "unit": "V"}}, "timeout_s": 60}.
Each expected name must be a `.meas` result in the netlist. ngspice runs as a separate program
(its licence stays its own). A netlist that runs without the expected numbers is INDETERMINATE,
never PASS: "it ran" proves nothing.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from c5t.core.locked import mismatch

from . import tools
from .result import CheckResult, RunError, Status, ToolMissingError

MEAS = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=\s*([-+]?\d[\d.]*(?:[eE][-+]?\d+)?)", re.MULTILINE)
FAILED_MEAS = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=?\s*failed", re.MULTILINE | re.IGNORECASE)


def parse_meas(text: str) -> tuple[dict[str, float], list[str]]:
    """Measurements ngspice printed, and the names it said failed."""
    found = {m.group(1).lower(): float(m.group(2)) for m in MEAS.finditer(text)}
    failed = sorted({m.group(1).lower() for m in FAILED_MEAS.finditer(text)})
    return found, failed


def compare(found: dict[str, float], expect: dict[str, Any]) -> tuple[list[str], list[str], float]:
    """(missing names, out-of-tolerance lines, worst relative error)."""
    missing, bad, worst = [], [], 0.0
    for name, want in sorted(expect.items()):
        got = found.get(name.lower())
        if got is None:
            missing.append(name)
            continue
        target = float(want["value"])
        tol = max(float(want.get("rel_tol", 0.0)) * abs(target), float(want.get("abs_tol", 0.0)))
        err = abs(got - target)
        worst = max(worst, err / abs(target) if target else err)
        if not math.isclose(got, target, abs_tol=tol, rel_tol=0.0):
            bad.append(f"{name} = {got:g} {want.get('unit', '')}, expected {target:g} +- {tol:g}")
    return missing, bad, worst


def check(data: dict[str, Any], base: Path) -> CheckResult:
    netlist = base / str(data.get("netlist", ""))
    expect = data.get("expect") or {}
    if not netlist.is_file() or not expect:
        return CheckResult(None, "1", Status.INDETERMINATE, {}, "netlist and expect are required")
    locked = mismatch(netlist, str(data.get("netlist_sha256", "")))
    if locked:
        return CheckResult(None, "1", Status.FAIL, {"netlist": netlist.name}, locked)
    try:
        exe = tools.find("ngspice")
        done = tools.run(
            [exe, "-b", netlist.name], netlist.parent, float(data.get("timeout_s", 60))
        )
    except ToolMissingError as exc:
        return CheckResult(None, "1", Status.SKIPPED, {}, str(exc))
    except RunError as exc:
        return CheckResult(None, "1", Status.INDETERMINATE, {}, str(exc))
    return _verdict(data, done.stdout + "\n" + done.stderr, done.returncode)


def _verdict(data: dict[str, Any], text: str, code: int) -> CheckResult:
    found, failed = parse_meas(text)
    missing, bad, worst = compare(found, data["expect"])
    evidence = {"measured": found, "failed_meas": failed, "exit_code": code,
                "tool": "ngspice " + tools.version("ngspice")}  # fmt: skip
    if missing or code != 0:
        why = f"ngspice gave no value for {missing}" if missing else f"ngspice exit {code}"
        return CheckResult(None, "1", Status.INDETERMINATE, evidence, why)
    if bad:
        return CheckResult(worst, "1", Status.FAIL, evidence, "; ".join(bad))
    if not data.get("reference"):
        return CheckResult(
            worst, "1", Status.INDETERMINATE, evidence, "no reference for the values"
        )
    evidence["reference"] = str(data["reference"])
    return CheckResult(worst, "1", Status.PASS, evidence, f"{len(found)} measurement(s) match")
