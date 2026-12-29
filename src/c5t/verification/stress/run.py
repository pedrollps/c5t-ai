"""Runs one stress case and decides whether it behaved as its case file says."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from c5t.verification.stress import faults
from c5t.verification.stress.cases import Case
from c5t.verification.stress.fingerprint import file_hash, payload_hash
from c5t.verification.stress.needs import missing
from c5t.verification.stress.verdict import Status, parse_status


@dataclass
class CaseResult:
    """What one case gave. outcome PASS means it behaved as expected, not that a claim passed."""

    id: str
    stage: str
    outcome: Status
    detail: str
    observed: list[str] = field(default_factory=list)
    false_pass: bool = False


STRESS_SRC = Path(__file__).resolve().parents[3]


def _expand(text: str, root: Path, tmp: Path) -> str:
    return (
        text.replace("{python}", os.environ.get("C5T_STRESS_PYTHON") or sys.executable)
        .replace("{root}", str(root))
        .replace("{tmp}", str(tmp))
        .replace("{input}", str(tmp / "input.json"))
    )


def _expand_all(value, root: Path, tmp: Path):
    """_expand on every string inside an inline input (dicts and lists too)."""
    if isinstance(value, str):
        return _expand(value, root, tmp)
    if isinstance(value, dict):
        return {k: _expand_all(v, root, tmp) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_all(v, root, tmp) for v in value]
    return value


def _prepare(case: Case, root: Path, tmp: Path, env: dict[str, str]) -> dict[str, str]:
    """Write the inline input to {tmp}/input.json and put the case's folders on PYTHONPATH."""
    if case.input is not None:
        text = json.dumps(_expand_all(case.input, root, tmp))
        (tmp / "input.json").write_text(text, encoding="utf-8", newline="\n")
    paths = [str((root / p).resolve()) for p in case.pythonpath] + [str(STRESS_SRC)]
    core = root / "core" / "src"  # every pack imports c5t.core, so it is always on the path
    if case.pythonpath and core.is_dir():
        paths.append(str(core.resolve()))
    old = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(paths + ([old] if old else []))
    return env


def _once(case: Case, root: Path) -> tuple[Status | None, dict | None, str]:
    tmp = Path(tempfile.mkdtemp(prefix=f"c5t-stress-{case.id}-"))
    try:
        cmd = [_expand(p, root, tmp) for p in case.cmd]
        target = _expand(case.fault_target, root, tmp)
        env = _prepare(case, root, tmp, dict(os.environ))
        cmd, env = faults.apply(case.fault, target, cmd, env, tmp, case.id)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=case.timeout_s,
                check=False,
                cwd=root,
            )
        except subprocess.TimeoutExpired:
            return None, None, f"hung past {case.timeout_s:g} s"
        except OSError as exc:
            return None, None, f"could not start: {exc}"
        status, payload = parse_status(proc.stdout)
        if status is None:
            last = (proc.stderr.strip().splitlines() or [""])[-1][:160]
            return (
                None,
                None,
                f"no verdict (exit {proc.returncode})" + (f": {last}" if last else ""),
            )
        art = file_hash(_expand(case.artifact, root, tmp))
        return status, payload, art
    finally:
        faults.cleanup(tmp)


def _judge(case: Case, status: Status, payload: dict) -> tuple[Status, str, bool]:
    false_pass = status is Status.PASS and Status.PASS not in case.expect
    if status not in case.expect:
        want = "/".join(sorted(case.expect))
        return Status.FAIL, f"gave {status}, expected {want}", false_pass
    reason = str(payload.get("reason", ""))
    if case.reason_has and case.reason_has not in reason:
        return Status.FAIL, f"gave {status} but reason lacks '{case.reason_has}'", False
    return Status.PASS, f"gave {status} as expected", False


def _runs_differ(runs: list) -> bool:
    """True when repeat runs gave different verdicts, receipts or artifact files."""
    return len({(s, payload_hash(p), a) for s, p, a in runs}) > 1


def run_case(case: Case, root: Path) -> CaseResult:
    """Run the case (repeat times for a repeat case) and judge the outcome."""
    root = Path(root).resolve()
    lacking = missing(case.needs)
    if lacking:
        return CaseResult(case.id, case.stage, Status.SKIPPED, "needs " + ", ".join(lacking))
    runs = [_once(case, root) for _ in range(max(1, case.repeat))]
    observed = [str(s) if s else "none" for s, _, _ in runs]
    for status, _payload, note in runs:
        if status is None:
            return CaseResult(case.id, case.stage, Status.FAIL, note, observed)
    status, payload, _ = runs[0]
    outcome, detail, false_pass = _judge(case, status, payload)
    if outcome is Status.PASS and _runs_differ(runs):
        outcome, detail = Status.FAIL, f"{case.repeat} runs differ (verdict, receipt or file)"
    return CaseResult(case.id, case.stage, outcome, detail, observed, false_pass)
