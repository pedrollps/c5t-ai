"""firmware.misra: cppcheck with its MISRA C:2012 addon; findings need a written deviation."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from c5t.verification.packs.firmware.build import BUNDLED_SOURCES, FILTER_FILES
from c5t.verification.packs.firmware.hashing import file_sha256
from c5t.verification.packs.firmware.result import CheckResult, Status, ToolMissingError
from c5t.verification.packs.firmware.verdict import input_error, tool_missing

TEMPLATE = "{file}\t{line}\t{severity}\t{id}\t{message}"
ROW = re.compile(r"^(.+?)\t(\d+)\t(\w+)\t([\w.-]+)\t(.*)$")
NOT_FINDINGS = {"missingIncludeSystem", "checkersReport", "unmatchedSuppression"}


def find_cppcheck() -> str:
    """cppcheck on PATH (or C5T_CPPCHECK), else ToolMissingError."""
    found = shutil.which(os.environ.get("C5T_CPPCHECK") or "cppcheck")
    if not found:
        raise ToolMissingError("cppcheck not on PATH")
    return found


def run_cppcheck(exe: str, files: list[Path], std: str) -> tuple[str, list[dict]]:
    """cppcheck's version and its findings (file, line, severity, id, message)."""
    version = subprocess.run(
        [exe, "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    ).stdout.strip()
    cmd = [
        exe,
        "--enable=warning,style,portability",
        "--addon=misra",
        f"--std={std}",
        "--quiet",
        f"--template={TEMPLATE}",
        *map(str, files),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    rows = []
    for line in (proc.stderr + "\n" + proc.stdout).splitlines():
        if (m := ROW.match(line)) and m[4] not in NOT_FINDINGS:
            rows.append(
                {
                    "file": Path(m[1]).name,
                    "line": int(m[2]),
                    "severity": m[3],
                    "id": m[4],
                    "message": m[5],
                }
            )
    return version, rows


def covered(finding: dict, deviations: list[dict]) -> dict | None:
    """The written deviation that covers a finding (same rule; same file when it names one)."""
    for dev in deviations:
        if dev["rule"] == finding["id"] and dev.get("file") in (None, finding["file"]):
            return dev
    return None


def _parse(data: Mapping[str, Any]) -> tuple[list[Path], list[dict]]:
    base = Path(str(data.get("base_dir", ".")))
    src = (base / data["source_dir"]).resolve() if data.get("source_dir") else BUNDLED_SOURCES
    files = [src / f for f in data.get("files", FILTER_FILES)]
    deviations = [dict(d) for d in data.get("deviations", [])]
    if any(not d.get("rule") or not d.get("reason") for d in deviations):
        raise ValueError("every deviation needs a rule and a reason")
    return files, deviations


def check_misra(data: Mapping[str, Any], ctx: object = None) -> CheckResult:
    """PASS: no finding, or every finding has a deviation with a reason, and the list is locked."""
    del ctx
    try:
        files, deviations = _parse(data)
    except (TypeError, ValueError) as exc:
        return input_error(exc)
    evidence: dict[str, Any] = {"files": {f.name: file_sha256(f) for f in files}}
    try:
        evidence["tool"], findings = run_cppcheck(
            find_cppcheck(), files, str(data.get("std", "c11"))
        )
    except ToolMissingError as exc:
        return tool_missing(exc, bool(data.get("optional", False)), evidence)
    open_ = [f for f in findings if covered(f, deviations) is None]
    evidence |= {"findings": findings, "open": open_, "deviations": deviations}
    return _judge(evidence, open_, bool(deviations), bool(data.get("deviations_locked")))


def _judge(
    evidence: dict[str, Any], open_: list[dict], has_devs: bool, locked: bool
) -> CheckResult:
    if open_:
        ids = ", ".join(sorted({f"{f['id']} ({f['file']}:{f['line']})" for f in open_}))
        return CheckResult(
            float(len(open_)),
            "findings",
            Status.FAIL,
            evidence,
            f"findings with no deviation: {ids}",
        )
    if has_devs and not locked:
        return CheckResult(
            0.0,
            "findings",
            Status.INDETERMINATE,
            evidence,
            "deviations are not locked by the owner yet",
        )
    evidence["reference"] = "MISRA C:2012 rules as checked by the cppcheck addon"
    used = len(evidence["findings"])
    return CheckResult(
        0.0,
        "findings",
        Status.PASS,
        evidence,
        f"no open MISRA or cppcheck finding ({used} with a deviation)",
    )
