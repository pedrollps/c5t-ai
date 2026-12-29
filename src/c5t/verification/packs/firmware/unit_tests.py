"""firmware.unit_tests: build and run the locked Unity tests of the filter, read Unity's summary."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from c5t.verification.packs.firmware.build import (
    BASE_FLAGS,
    BUNDLED_SOURCES,
    UBSAN,
    _compile,
    compiler_version,
    find_compiler,
    ubsan_works,
    work_dir,
)
from c5t.verification.packs.firmware.hashing import file_sha256
from c5t.verification.packs.firmware.result import CheckResult, Status, ToolMissingError
from c5t.verification.packs.firmware.verdict import input_error, tool_missing

UNITY = BUNDLED_SOURCES / "unity"
TESTS = BUNDLED_SOURCES / "tests" / "test_rc_lpf.c"
SUMMARY = re.compile(r"^(\d+) Tests (\d+) Failures (\d+) Ignored", re.MULTILINE)
LINE = re.compile(r"^.*?:(\d+):(\w+):(PASS|FAIL|IGNORE)(?::\s*(.*))?$", re.MULTILINE)


def check_unit_tests(data: Mapping[str, Any], ctx: object = None) -> CheckResult:
    """PASS only when the test file is the locked one and every Unity test passes."""
    del ctx
    try:
        base = Path(str(data.get("base_dir", ".")))
        tests = (base / data["tests"]).resolve() if data.get("tests") else TESTS
        source = (base / data["source_dir"]).resolve() if data.get("source_dir") else None
        lock = str(data.get("tests_sha256", ""))
    except (TypeError, ValueError) as exc:
        return input_error(exc)
    evidence: dict[str, Any] = {"tests": tests.name, "tests_sha256": file_sha256(tests)}
    if lock and evidence["tests_sha256"] != lock:
        return CheckResult(
            None, "", Status.FAIL, evidence, "the test file changed since the owner locked it"
        )
    try:
        run = _build_and_run(
            tests, source or BUNDLED_SOURCES, data.get("cc"), float(data.get("timeout_s", 60))
        )
    except ToolMissingError as exc:
        return tool_missing(exc, bool(data.get("optional", False)), evidence)
    evidence |= run
    return _judge(evidence, bool(lock))


def _build_and_run(tests: Path, src: Path, cc_name: str | None, timeout: float) -> dict:
    cc = find_compiler(cc_name)
    with work_dir() as tmp:
        work = Path(tmp)
        flags = (*BASE_FLAGS, *UBSAN) if ubsan_works(cc, work) else BASE_FLAGS
        exe = work / ("unit_tests.exe" if os.name == "nt" else "unit_tests")
        sources = [UNITY / "unity.c", tests, src / "rc_lpf_q15.c"]
        flags = (*flags, "-I", str(UNITY))
        built = _compile(cc, flags, sources, src, exe)
        out = {
            "compiler": cc,
            "compiler_version": compiler_version(cc),
            "flags": list(flags),
            "filter_sha256": file_sha256(src / "rc_lpf_q15.c"),
        }
        if built.returncode != 0:
            return out | {"built": False, "build_log": built.stderr.strip()[-2000:]}
        try:
            proc = subprocess.run(
                [str(exe)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return out | {"built": True, "timed_out": True}
    return out | {"built": True, "exit_code": proc.returncode, "output": proc.stdout[-4000:]}


def _judge(evidence: dict[str, Any], locked: bool) -> CheckResult:
    if not evidence["built"]:
        return CheckResult(None, "", Status.FAIL, evidence, "the unit tests do not compile")
    if evidence.get("timed_out"):
        return CheckResult(None, "", Status.FAIL, evidence, "the unit tests timed out")
    found = SUMMARY.search(evidence["output"])
    if not found:
        return CheckResult(
            None,
            "",
            Status.FAIL,
            evidence,
            f"no Unity summary (exit code {evidence['exit_code']}): it crashed",
        )
    total, failed, ignored = map(int, found.groups())
    evidence["results"] = [
        {"test": m[1], "line": int(m[0]), "result": m[2], "message": m[3]}
        for m in LINE.findall(evidence["output"])
    ]
    evidence |= {"total": total, "failed": failed, "ignored": ignored}
    return _count_verdict(evidence, locked)


def _count_verdict(evidence: dict[str, Any], locked: bool) -> CheckResult:
    total = evidence["total"]
    if evidence["failed"] or evidence["exit_code"] != 0:
        names = ", ".join(r["test"] for r in evidence["results"] if r["result"] == "FAIL")
        return CheckResult(
            float(evidence["failed"]), "tests", Status.FAIL, evidence, f"failed: {names}"
        )
    if evidence["ignored"] or not total:
        return CheckResult(
            0.0,
            "tests",
            Status.INDETERMINATE,
            evidence,
            "some tests were ignored, or there were none",
        )
    if not locked:
        return CheckResult(
            0.0,
            "tests",
            Status.INDETERMINATE,
            evidence,
            "all tests pass, but the test file has no lock from the owner",
        )
    evidence["reference"] = f"locked Unity tests ({evidence['tests_sha256']})"
    return CheckResult(0.0, "tests", Status.PASS, evidence, f"all {total} unit tests pass")
