"""Runs the project's tests with pytest and reads each test's outcome from its JUnit XML report."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .result import ToolMissingError


class RunError(RuntimeError):
    """pytest did not finish or wrote no report."""


def node_id(classname: str, name: str) -> str:
    """tests.test_rc + test_tau -> tests/test_rc.py::test_tau (classes keep their ::Class part)."""
    parts = classname.split(".")
    for cut in range(len(parts), 0, -1):
        if parts[cut - 1].startswith("test_"):
            path = "/".join(parts[:cut]) + ".py"
            return "::".join([path, *parts[cut:], name])
    return f"{classname}::{name}"


def outcomes(report: Path) -> dict[str, str]:
    """passed, failed, error or skipped per test node id."""
    text = report.read_bytes()
    if b"<!DOCTYPE" in text or b"<!ENTITY" in text:
        raise RunError("test report holds a DOCTYPE or ENTITY; pytest never writes one")
    root = ET.fromstring(text)  # noqa: S314 (pytest's own report, entities refused above)
    out = {}
    for case in root.iter("testcase"):
        status = "passed"
        for child, word in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            if case.find(child) is not None:
                status = word
        out[node_id(case.get("classname", ""), case.get("name", ""))] = status
    return out


def run(project: Path, timeout_s: int) -> dict[str, str]:
    """Every test's outcome; RunError when pytest times out or writes nothing."""
    if importlib.util.find_spec("pytest") is None:
        raise ToolMissingError("pytest is not installed")
    with tempfile.TemporaryDirectory(prefix="fxbug-report-") as tmp:
        report = Path(tmp) / "junit.xml"
        # Only pytest itself: plugins that happen to be installed next to c5t (coverage, testmon,
        # typeguard...) never load into the project's run, which also halves pytest's start
        # (0.4 s to 0.2 s, and the bench starts it hundreds of times). A project that needs a
        # plugin names it in its own pytest.ini with -p, and that still loads.
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
        env.pop("PYTEST_ADDOPTS", None)
        try:
            subprocess.run(  # noqa: S603 (fixed argv)
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={report}",
                ],
                cwd=project,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise RunError(f"tests did not finish in {timeout_s} s") from exc
        if not report.is_file():
            raise RunError("pytest wrote no report")
        return outcomes(report)
