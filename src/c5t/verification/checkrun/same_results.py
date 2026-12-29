"""Checks that the fast gate and suite give the same results as the slow ones, and catch a failure.

    python -m c5t.verification.checkrun.same_results [repo] [--workers N] [--seed S] [--skip-serial]

Three parts, one JSON report, exit 0 only when nothing differs and both planted failures are
caught:

1. Suite, test by test: one test at a time (``-n 0``), side by side (``-n N``), and side by side
   in a shuffled order (``shuffle`` plugin, seed S), each test's outcome compared by its id.
   A test that passes only in one order, or only alone, shows up here.
2. Gate, step by step: one step at a time with no cache, side by side with no cache (each step's
   exit code and output compared), then side by side with the cache twice (each step's exit code
   compared with the slow run; the second run must take every passing step from the cache).
3. Planted failures, in a copy of the repo: an unused import in a source file and a test that
   fails. The fast gate (cache on, warm from part 2) must fail on lint and the side-by-side suite
   must report the planted test as failed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

PKG = __package__ or "c5t.verification.checkrun"
PLANTED_TEST = "test_planted_failure.py"
PLANTED_SRC = "planted_unused_import.py"
TIMINGS = re.compile(r"\b\d+(\.\d+)?\s?(ms|s|secs?|seconds)\b")
# cargo's progress lines: which crates it had to check again depends on what ran before, and
# steps side by side wait for its shared lock. Warnings and errors are kept.
WAITS = re.compile(
    r"^\s*(Blocking waiting for file lock|Checking|Compiling|Fresh)\b.*\n?", re.MULTILINE
)
IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", ".ruff_cache", ".git", "target")


def outcomes(report: Path) -> dict[str, str]:
    """Each test's outcome from pytest's JUnit report: passed, failed, error or skipped."""
    text = report.read_text("utf-8")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("unexpected DTD in the pytest report")
    out = {}
    for case in ET.fromstring(text).iter("testcase"):  # noqa: S314 (pytest's report, DTD refused)
        status = "passed"
        for child, word in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            if case.find(child) is not None:
                status = word
        key = f"{case.get('classname', '')}::{case.get('name', '')}"
        if key in out:
            raise ValueError(f"duplicate test id: {key}")
        out[key] = status
    return out


def pytest_run(root: Path, args: list[str], env: dict[str, str] | None = None) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="c5t-same-") as tmp:
        report = Path(tmp) / "junit.xml"
        argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args]
        subprocess.run(  # noqa: S603 (fixed argv)
            [*argv, f"--junitxml={report}"],
            cwd=root,
            env={**os.environ, **(env or {})},
            capture_output=True,
            check=False,
        )
        return outcomes(report) if report.is_file() else {}


def differences(a: dict[str, str], b: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"test": t, "first": a.get(t, "missing"), "second": b.get(t, "missing")}
        for t in sorted(set(a) | set(b))
        if a.get(t) != b.get(t)
    ]


def suite(root: Path, workers: int, seed: str, serial: bool) -> dict[str, Any]:
    parallel = pytest_run(root, ["-n", str(workers)])
    shuffled = pytest_run(
        root, ["-n", str(workers), "-p", f"{PKG}.shuffle"], {"C5T_SHUFFLE_SEED": seed}
    )
    out: dict[str, Any] = {
        "tests": len(parallel),
        "parallel_vs_shuffled": differences(parallel, shuffled),
        "seed": seed,
    }
    if serial:
        out["serial_vs_parallel"] = differences(pytest_run(root, ["-n", "0"]), parallel)
    return out


def gate_run(root: Path, env: dict[str, str]) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="c5t-same-gate-") as tmp:
        data = Path(tmp) / "gate.json"
        data.write_text(json.dumps({"root": str(root)}), "utf-8")
        done = subprocess.run(  # noqa: S603 (fixed argv)
            [sys.executable, "-m", f"{PKG}.gate", "gate.repo", "--input", str(data)],
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=False,
        )
    return json.loads(done.stdout)


def _rows(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["step"]: s for s in result["evidence"]["steps"]}


def _said(row: dict[str, Any]) -> tuple[Any, str]:
    """A step's exit and output, without elapsed times or cargo's progress lines."""
    return row.get("exit"), TIMINGS.sub("<time>", WAITS.sub("", row.get("tail") or ""))


def gate(root: Path, cache: Path) -> dict[str, Any]:
    slow = _rows(gate_run(root, {"C5T_GATE_WORKERS": "1", "C5T_GATE_CACHE": "0"}))
    fast = _rows(gate_run(root, {"C5T_GATE_CACHE": "0"}))
    cached = [_rows(gate_run(root, {"C5T_GATE_CACHE": str(cache)})) for _ in range(2)]
    steps = sorted(set(slow) | set(fast))
    out = [
        {"step": s, "slow": slow.get(s, {}).get("exit"), "fast": fast.get(s, {}).get("exit")}
        for s in steps
        if _said(slow.get(s, {})) != _said(fast.get(s, {}))
    ]
    for run in cached:
        out += [
            {"step": s, "slow": slow[s]["exit"], "cached": run.get(s, {}).get("exit")}
            for s in steps
            if run.get(s, {}).get("exit") != slow[s]["exit"]
        ]
    missed = [s for s, r in cached[1].items() if r["exit"] == 0 and "cached" not in r]
    return {"steps": len(steps), "differences": out, "not_taken_from_cache": missed}


def plant(root: Path, cache: Path, workers: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="c5t-plant-") as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(root, copy, ignore=IGNORE)
        target = next((copy / "src").rglob("__init__.py")).parent
        (target / PLANTED_SRC).write_text('"""Planted: an unused import."""\n\nimport os\n')
        tests = copy / "planted_tests"
        tests.mkdir()
        (tests / PLANTED_TEST).write_text("def test_planted():\n    assert 1 == 2\n")
        result = gate_run(copy, {"C5T_GATE_CACHE": str(cache)})
        ran = pytest_run(copy, ["-n", str(workers), "planted_tests"])
    failed_steps = [s["step"] for s in result["evidence"]["steps"] if s["exit"] not in (0, None)]
    planted = [t for t, o in ran.items() if "test_planted" in t and o == "failed"]
    return {
        "gate": result["status"],
        "gate_failed_steps": failed_steps,
        "gate_caught": result["status"] == "FAIL" and "lint" in failed_steps,
        "suite_caught": bool(planted),
    }


def ok(report: dict[str, Any]) -> bool:
    s, g, p = report["suite"], report["gate"], report["plant"]
    same_suite = not s["parallel_vs_shuffled"] and not s.get("serial_vs_parallel")
    same_gate = not g["differences"] and not g["not_taken_from_cache"]
    return bool(s["tests"]) and same_suite and same_gate and p["gate_caught"] and p["suite_caught"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="same_results", description=__doc__.splitlines()[0])
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    parser.add_argument("--seed", default="2026")
    parser.add_argument("--skip-serial", action="store_true", help="leave out the -n 0 run")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    with tempfile.TemporaryDirectory(prefix="c5t-same-cache-") as tmp:
        cache = Path(tmp) / "gate-cache.json"
        report = {
            "gate": gate(root, cache),
            "plant": plant(root, cache, args.workers),
            "suite": suite(root, args.workers, args.seed, not args.skip_serial),
        }
    report["same"] = ok(report)
    print(json.dumps(report, indent=1))
    return 0 if report["same"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
