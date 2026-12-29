"""ecvt.reengage: after each re-engage request, the response must come within the deadline.

The rule is the bounded-response formula G(trigger -> F[0, deadline] response), read from a
locked criteria file. The value is the worst lateness in seconds (positive = late), which is
also the formula's robustness with the sign flipped. Late anywhere is FAIL. A trace that ends
before a deadline without the response is INDETERMINATE: it can't say either way.
"""

from __future__ import annotations

import csv
import tomllib
from pathlib import Path

from c5t.core.locked import mismatch, sha256_file

from .result import CheckResult, Status


def _rises(rows: list[dict], column: str, value: str) -> list[float]:
    """Times where `column` becomes `value` (it wasn't on the row before)."""
    times, before = [], None
    for row in rows:
        now = row[column].strip() == value
        if now and before is False:
            times.append(float(row["t"]))
        before = now
    return times


def lateness(rows: list[dict], rule: dict) -> tuple[list[float | None], float]:
    """For each trigger, response delay minus deadline (None if the trace ended first)."""
    triggers = _rises(rows, rule["trigger_column"], str(rule["trigger_value"]))
    answers = [
        float(r["t"])
        for r in rows
        if r[rule["response_column"]].strip() == str(rule["response_value"])
    ]
    end = float(rows[-1]["t"]) if rows else 0.0
    out: list[float | None] = []
    for t0 in triggers:
        hit = next((t for t in answers if t >= t0), None)
        if hit is None:
            out.append(None if end - t0 < rule["deadline_s"] else end - t0 - rule["deadline_s"])
        else:
            out.append(hit - t0 - rule["deadline_s"])
    return out, end


def check_reengage(data: dict, base: Path) -> CheckResult:
    crit_path, trace_path = base / data["criteria"], base / data["trace"]
    problem = mismatch(crit_path, data.get("criteria_sha256", ""))
    evidence: dict = {"criteria": data["criteria"], "trace": data["trace"]}
    if problem:
        return CheckResult(None, "s", Status.FAIL, evidence, problem)
    rule = tomllib.loads(crit_path.read_text("utf-8"))["rule"]
    with trace_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    late, _end = lateness(rows, rule)
    evidence.update(trace_sha256=sha256_file(trace_path), rule=rule, lateness_s=late)
    if not late:
        return CheckResult(
            None, "s", Status.INDETERMINATE, evidence, "no re-engage request in the trace"
        )
    known = [x for x in late if x is not None]
    worst = max(known) if known else None
    if worst is not None and worst > 0:
        deadline = rule["deadline_s"]
        why = f"{rule['response_value']} came {worst:+.3f} s after the {deadline} s deadline"
        return CheckResult(round(worst, 6), "s", Status.FAIL, evidence, why)
    if None in late:
        return CheckResult(
            worst, "s", Status.INDETERMINATE, evidence, "the trace ends before a deadline"
        )
    evidence["reference"] = data.get("reference") or data["criteria"]
    why = f"every response within {rule['deadline_s']} s (worst {worst:+.3f} s)"
    return CheckResult(round(worst, 6), "s", Status.PASS, evidence, why)
