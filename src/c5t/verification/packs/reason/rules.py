"""reason.rules: run locked CLIPS rules over a trace and report what they flag.

The trace's rows become (sample ...) facts, with two marks computed here so rules stay short:
first-of-request (the command just became DRIVE) and first-engaged (the clutch just became
ENGAGED while DRIVE is commanded). Limits come from the input. Rules assert
(finding (rule) (t) (severity fail|warn) (text)). Any fail is FAIL; only warnings is PASS
with the warnings listed; nothing flagged is PASS. CLIPS (via clipspy) is a forward-chaining
rule engine: a new sanity rule is a few lines of .clp, no Python.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from c5t.core.locked import mismatch, sha256_file

from .result import CheckResult, Status, ToolMissingError

TEMPLATES = (
    "(deftemplate sample (slot t) (slot cmd) (slot state) (slot belt (default 0))"
    " (slot first-of-request (default no)) (slot first-engaged (default no)))",
    "(deftemplate limit (slot name) (slot value))",
    "(deftemplate finding (slot rule) (slot t) (slot severity) (slot text))",
)
MAX_FIRINGS = 100_000


def _clips() -> Any:
    try:
        import clips
    except ImportError as exc:
        raise ToolMissingError("clipspy is not installed (pip install c5t[reason])") from exc
    return clips


def samples(rows: list[dict[str, str]]) -> list[str]:
    """One (sample ...) fact per row, with the request and engage marks."""
    facts, before = [], {"drive_cmd": "", "drive_state": ""}
    for row in rows:
        cmd, state = row["drive_cmd"].strip(), row["drive_state"].strip()
        request = cmd == "DRIVE" and before["drive_cmd"] != "DRIVE"
        engaged = state == "ENGAGED" and cmd == "DRIVE" and before["drive_state"] != "ENGAGED"
        belt = row.get("belt_temp_c", "0").strip() or "0"
        facts.append(
            f"(sample (t {float(row['t'])}) (cmd {cmd}) (state {state}) (belt {float(belt)}) "
            f"(first-of-request {'yes' if request else 'no'}) "
            f"(first-engaged {'yes' if engaged else 'no'}))"
        )
        before = {"drive_cmd": cmd, "drive_state": state}
    return facts


def findings(rules: Path, facts: list[str], limits: dict[str, float]) -> list[dict]:
    clips = _clips()
    env = clips.Environment()
    for template in TEMPLATES:
        env.build(template)
    env.load(str(rules))
    for name, value in sorted(limits.items()):
        env.assert_string(f"(limit (name {name}) (value {float(value)}))")
    for fact in facts:
        env.assert_string(fact)
    env.run(MAX_FIRINGS)
    out = [
        {
            "rule": str(f["rule"]),
            "t": float(f["t"]),
            "severity": str(f["severity"]),
            "text": str(f["text"]),
        }
        for f in env.facts()
        if f.template.name == "finding"
    ]
    return sorted(out, key=lambda f: (f["t"], f["rule"]))


def check_rules(data: dict, base: Path) -> CheckResult:
    rules_path, trace_path = base / data["rules"], base / data["trace"]
    evidence: dict[str, Any] = {"rules": data["rules"], "trace": data["trace"]}
    problem = mismatch(rules_path, data.get("rules_sha256", ""))
    if problem:
        return CheckResult(None, "", Status.FAIL, evidence, problem)
    with trace_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    try:
        found = findings(rules_path, samples(rows), data.get("limits", {}))
    except ToolMissingError as exc:
        return CheckResult(None, "", Status.SKIPPED, evidence | {"skip": "tool_missing"}, str(exc))
    evidence |= {
        "rules_sha256": sha256_file(rules_path),
        "trace_sha256": sha256_file(trace_path),
        "findings": found,
    }
    fails = [f for f in found if f["severity"] == "fail"]
    if fails:
        return CheckResult(
            len(fails),
            "findings",
            Status.FAIL,
            evidence,
            "; ".join(f"{f['rule']} at {f['t']} s: {f['text']}" for f in fails),
        )
    evidence["reference"] = data.get("reference") or f"locked {data['rules']}"
    warn = len(found)
    return CheckResult(
        warn,
        "findings",
        Status.PASS,
        evidence,
        f"no rule failed ({warn} warning{'s' if warn != 1 else ''})",
    )
