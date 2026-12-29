"""circuit.kicad_drc: KiCad's own design-rule check on a locked board, read from its JSON report.

Input: {"board": "x.kicad_pcb", "board_sha256": "...", "schematic_parity": true,
"allow_warnings": true, "reference": "the board's own KiCad rules", "timeout_s": 300}.
Runs `kicad-cli pcb drc --format json --severity-all` as a separate program (KiCad's GPL stays
with KiCad). PASS only with no errors (and no warnings unless allowed); exit code 5 just means
violations were found, so the report is still read.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from c5t.core.locked import mismatch

from . import tools
from .result import CheckResult, RunError, Status, ToolMissingError

SECTIONS = ("violations", "unconnected_items", "schematic_parity")


def count(report: dict[str, Any]) -> dict[str, int]:
    """Errors and warnings over every section of the report."""
    out = {"error": 0, "warning": 0}
    for section in SECTIONS:
        for item in report.get(section) or []:
            sev = str(item.get("severity", "error")).lower()
            out[sev if sev in out else "error"] += 1
    return out


def first_problems(report: dict[str, Any], limit: int = 5) -> list[str]:
    items = [i for s in SECTIONS for i in report.get(s) or []]
    return [
        f"{i.get('severity', '?')}: {i.get('description') or i.get('type', '?')}"
        for i in items[:limit]
    ]


def argv(exe: str, board: Path, out: Path, parity: bool) -> list[str]:
    args = [exe, "pcb", "drc", "--format", "json", "--severity-all", "--output", str(out)]
    return [*args, *(["--schematic-parity"] if parity else []), str(board)]


def check(data: dict[str, Any], base: Path) -> CheckResult:
    board = base / str(data.get("board", ""))
    if not board.is_file():
        return CheckResult(None, "violations", Status.INDETERMINATE, {}, "board file is required")
    locked = mismatch(board, str(data.get("board_sha256", "")))
    if locked:
        return CheckResult(None, "violations", Status.FAIL, {"board": board.name}, locked)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "drc.json"
        try:
            exe = tools.find("kicad-cli")
            args = argv(exe, board, out, bool(data.get("schematic_parity", True)))
            done = tools.run(args, board.parent, float(data.get("timeout_s", 300)))
            report = json.loads(out.read_text("utf-8"))
        except ToolMissingError as exc:
            return CheckResult(None, "violations", Status.SKIPPED, {}, str(exc))
        except (RunError, OSError, ValueError) as exc:
            return CheckResult(
                None, "violations", Status.INDETERMINATE, {}, f"no DRC report: {exc}"
            )
    return _verdict(data, report, done.returncode)


def _verdict(data: dict[str, Any], report: dict[str, Any], code: int) -> CheckResult:
    n = count(report)
    evidence = {"counts": n, "first": first_problems(report), "exit_code": code,
                "kicad_version": report.get("kicad_version", "")}  # fmt: skip
    bad = n["error"] + (0 if data.get("allow_warnings", True) else n["warning"])
    if bad:
        return CheckResult(float(bad), "violations", Status.FAIL, evidence, f"{bad} DRC problem(s)")
    if not data.get("reference"):
        return CheckResult(0.0, "violations", Status.INDETERMINATE, evidence, "no reference rules")
    evidence["reference"] = str(data["reference"])
    return CheckResult(0.0, "violations", Status.PASS, evidence, "no DRC errors")
