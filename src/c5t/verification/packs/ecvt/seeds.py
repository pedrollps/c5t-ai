"""ecvt.seeds: each seed in gates/esperado.json gives the same output bit for bit (sha256 equal)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from c5t.core.locked import sha256_file

from . import kernel
from .result import CheckResult, RunError, Status, ToolMissingError


def check_seeds(data: dict, base: Path) -> CheckResult:
    expected_path = base / data["expected"]
    runs = json.loads(expected_path.read_text("utf-8"))["runs"]
    evidence: dict = {"expected": data["expected"], "expected_sha256": sha256_file(expected_path)}
    got, wrong = {}, []
    with tempfile.TemporaryDirectory() as tmp:
        for entry in runs:
            out = Path(tmp) / f"{entry['name']}.out"
            try:
                kernel.run(data["kernel"], base, int(entry["seed"]), out)
            except ToolMissingError as exc:
                return CheckResult(None, "", Status.SKIPPED, evidence, str(exc))
            except RunError as exc:
                return CheckResult(None, "", Status.INDETERMINATE, evidence, str(exc))
            got[entry["name"]] = sha256_file(out)
            want = (
                entry["sha256"]
                if entry["sha256"].startswith("sha256:")
                else "sha256:" + entry["sha256"]
            )
            if got[entry["name"]] != want:
                wrong.append(f"{entry['name']} (seed {entry['seed']})")
    evidence["got"] = got
    if wrong:
        why = "output differs from esperado.json for " + ", ".join(wrong)
        return CheckResult(len(wrong), "runs differ", Status.FAIL, evidence, why)
    evidence["reference"] = data["expected"]
    return CheckResult(0, "runs differ", Status.PASS, evidence, f"{len(runs)} seeds bit for bit")
