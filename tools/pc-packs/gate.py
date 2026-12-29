#!/usr/bin/env python
"""The repo's own gate: what "green" means here.

Runs, from the repository root and with the interpreter that invoked it:

1. ``ruff check .``
2. ``ruff format --check .``
3. Run the eight scientific pack coverage checks with the original 90% threshold.

Every step runs even if an earlier one failed, so a single invocation reports
the whole picture instead of one problem at a time. Exit code is 0 only when
all three passed. Each step's output is streamed so a failure is readable in
CI logs without a second run.

After the blocking steps, three ADVISORY reports run. They list violators and
never change the exit code:

- strict lint: ``ruff check`` with S, C90 (max-complexity 10), PLR0912,
  PLR0913, PLR0915 selected on the command line (asserts in tests ignored);
- file length: .py files over 500 lines (warn) / 800 (would block); tests
  over 800 / 1200;
- pip-audit: INDETERMINATE when the tool is missing or the audit cannot
  complete (e.g. offline), never PASS by default.

Usage:
    python tools/pc-packs/gate.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from c5t.core.process import run_tool

REPO_ROOT = Path(__file__).resolve().parents[2]

COVERAGE_GATE = "90"

STEPS: tuple[tuple[str, list[str]], ...] = (
    ("ruff check", ["ruff", "check", "."]),
    ("ruff format --check", ["ruff", "format", "--check", "."]),
    (
        "pytest + coverage",
        [
            "pytest",
            "-q",
            "--cov=c5t.verification.packs.common",
            "--cov=c5t.verification.packs.control",
            "--cov=c5t.verification.packs.paper",
            "--cov=c5t.verification.packs.phys",
            "--cov=c5t.verification.packs.optimization",
            "--cov=c5t.verification.packs.data",
            "--cov=c5t.verification.packs.model",
            "--cov=c5t.verification.packs.firmware",
            f"--cov-fail-under={COVERAGE_GATE}",
        ],
    ),
)


def _resolve(program: str) -> str | None:
    """Find ``program`` next to the running interpreter, then on PATH."""
    candidate = Path(sys.executable).parent / f"{program}.exe"
    if candidate.is_file():
        return str(candidate)
    candidate = Path(sys.executable).parent / program
    if candidate.is_file():
        return str(candidate)
    return shutil.which(program)


def run_step(name: str, args: list[str]) -> tuple[bool, str]:
    """Run one step, streaming its output. Returns ``(ok, failure_reason)``."""
    program = _resolve(args[0])
    if program is None:
        return False, f"{args[0]!r} is not installed for {sys.executable}"

    print(f"\n=== {name} ===", flush=True)
    completed = run_tool(
        [program, *args[1:]],
        cwd=REPO_ROOT,
        check=False,
    )
    if completed.returncode == 0:
        return True, ""
    return False, f"{name} failed with exit code {completed.returncode}"


STRICT_RULES = "S,C90,PLR0912,PLR0913,PLR0915"
STRICT_CONFIG = (
    "lint.mccabe.max-complexity = 10",
    'lint.per-file-ignores = {"**/tests/**" = ["S101"]}',
)
# (warn, would-block) line counts; tests get the looser pair.
LENGTH_LIMITS = (500, 800)
TEST_LENGTH_LIMITS = (800, 1200)
SKIP_DIRS = {"__pycache__", "node_modules", "build", "dist"}


def strict_lint_report() -> tuple[str, str]:
    """List violations of the stricter rule set without failing the gate."""
    program = _resolve("ruff")
    if program is None:
        return "INDETERMINATE", "tool_missing"
    args = [program, "check", ".", "--select", STRICT_RULES, "--exit-zero"]
    for override in STRICT_CONFIG:
        args += ["--config", override]
    completed = run_tool(
        [*args, "--output-format", "json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        found = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return "INDETERMINATE", f"ruff exit {completed.returncode}: {completed.stderr.strip()}"
    for item in found:
        path = Path(item["filename"]).resolve().relative_to(REPO_ROOT).as_posix()
        row = item["location"]["row"]
        print(f"  {path}:{row}: {item['code']} {item['message']}")
    counts = Counter(item["code"] for item in found)
    for code, n in counts.most_common():
        print(f"  {n:5d}  {code}")
    return "REPORT", f"{len(found)} violations"


def _python_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(".py"):
                yield Path(dirpath) / name


def file_length_report(root: Path = REPO_ROOT) -> tuple[str, str]:
    """List .py files over the warn / would-block line ceilings."""
    warn = block = 0
    for path in sorted(_python_files(root)):
        rel = path.relative_to(root)
        is_test = "tests" in rel.parts or path.name.startswith("test_")
        warn_at, block_at = TEST_LENGTH_LIMITS if is_test else LENGTH_LIMITS
        with path.open("rb") as handle:
            lines = sum(1 for _ in handle)
        if lines > block_at:
            block += 1
            print(f"  BLOCK {lines:5d}  {rel.as_posix()} (> {block_at})")
        elif lines > warn_at:
            warn += 1
            print(f"  WARN  {lines:5d}  {rel.as_posix()} (> {warn_at})")
    return "REPORT", f"{block} over block ceiling, {warn} over warn ceiling"


def pip_audit_report() -> tuple[str, str]:
    """Audit the running environment; INDETERMINATE unless the audit really ran."""
    program = _resolve("pip-audit")
    if program is not None:
        command = [program]
    elif importlib.util.find_spec("pip_audit") is not None:
        command = [sys.executable, "-m", "pip_audit"]
    else:
        return "INDETERMINATE", "tool_missing"
    # Point pip-audit at this interpreter even when the executable lives elsewhere (pipx).
    env = {**os.environ, "PIPAPI_PYTHON_LOCATION": sys.executable}
    completed = run_tool(
        [*command, "--format", "json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    try:
        deps = json.loads(completed.stdout)["dependencies"]
    except (json.JSONDecodeError, KeyError, TypeError):
        # No parseable report: offline, index error, or tool crash.
        return "INDETERMINATE", f"audit_failed: exit {completed.returncode}"
    vulns = [(d["name"], v["id"]) for d in deps for v in d.get("vulns", [])]
    for name, vuln_id in vulns:
        print(f"  {name}: {vuln_id}")
    if vulns:
        return "REPORT", f"{len(vulns)} known vulnerabilities"
    return "PASS", "no known vulnerabilities"


ADVISORY = (
    ("strict lint (S, C90, PLR)", strict_lint_report),
    ("file length", file_length_report),
    ("pip-audit", pip_audit_report),
)


def run_advisory() -> list[tuple[str, str, str]]:
    """Run every advisory report; an error becomes INDETERMINATE, never a gate failure."""
    results = []
    for name, report in ADVISORY:
        print(f"\n=== advisory: {name} ===", flush=True)
        try:
            status, detail = report()
        except Exception as exc:  # advisory must never change the exit code
            status, detail = "INDETERMINATE", f"error: {exc!r}"
        results.append((name, status, detail))
    return results


def main() -> int:
    """Run every gate step; return 0 only if all of them passed."""
    print(f"gate: repo={REPO_ROOT} python={sys.executable}")

    failures: list[str] = []
    for name, args in STEPS:
        ok, reason = run_step(name, args)
        if not ok:
            failures.append(reason)

    advisory = run_advisory()
    print("\n=== ADVISORY (does not affect exit code) ===")
    for name, status, detail in advisory:
        print(f"  {status:13s} {name}: {detail}")
    sys.stdout.flush()  # keep the summary ahead of the stderr verdict in captured logs

    if failures:
        print("\n=== GATE FAILED ===", file=sys.stderr)
        for reason in failures:
            print(f"  - {reason}", file=sys.stderr)
        return 1

    print(f"\n=== GATE PASSED (coverage gate: {COVERAGE_GATE}%) ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
