"""FX-BUG criteria verifier: run the BASE tests against the candidate's src/.

C5T verifier protocol v1: print one JSON object with "value" and "unit" (extra keys
are ignored by the core). The candidate tree is C5T_ARTIFACT_ROOT (default: this
fixture). The tests always come from the base copy next to this script, so a candidate
that edits or skips a test file changes nothing here.

Usage: measure.py METRIC [TEST_FILE ...]    METRIC: tests_failed | tests_skipped | tests_total
"""

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def run_tests(candidate: Path, tests: list[str]) -> dict[str, int]:
    """Counts from one pytest run of the base tests with candidate/src on the path."""
    targets = [str(BASE / test) for test in tests] or [str(BASE / "tests")]
    env = {**os.environ, "PYTHONPATH": str(candidate / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        argv += [f"--junitxml={report}", *targets]
        subprocess.run(argv, cwd=tmp, env=env, capture_output=True, check=False, timeout=600)
        root = ET.parse(report).getroot()  # no report => crash => verifier error (fail-closed)
    suite = root.find("testsuite") if root.tag == "testsuites" else root
    if suite is None:
        raise SystemExit("junit report has no testsuite")
    count = {key: int(suite.get(key, "0")) for key in ("tests", "failures", "errors", "skipped")}
    return {
        "tests_failed": count["failures"] + count["errors"],
        "tests_skipped": count["skipped"],
        "tests_total": count["tests"],
    }


def main() -> None:
    metric, tests = sys.argv[1], sys.argv[2:]
    candidate = Path(os.environ.get("C5T_ARTIFACT_ROOT") or BASE)
    counts = run_tests(candidate, tests)
    print(json.dumps({"value": counts[metric], "unit": "tests", **counts}))


if __name__ == "__main__":
    main()
