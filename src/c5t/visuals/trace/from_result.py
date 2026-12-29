"""Turns a pack check result into a Rerun recording: its trace with the worst point, or series."""

from __future__ import annotations

from pathlib import Path

from . import recording, worst


def rule_from_evidence(evidence: dict) -> dict | None:
    """The eCVT re-engage evidence carries its rule; give it the trace tool's 'response' kind."""
    rule = evidence.get("rule")
    if isinstance(rule, dict) and "deadline_s" in rule:
        return {"kind": "response", **rule}
    return None


def record(result: dict, base: Path, out: Path) -> dict:
    """Write `out` from the result's evidence. Paths in the evidence are relative to `base`."""
    evidence = result.get("evidence") or {}
    name = out.stem
    if evidence.get("trace"):
        rows = worst.read_trace(base / evidence["trace"])
        rule = rule_from_evidence(evidence)
        found = worst.find(rows, rule) if rule else worst.Worst(None, None, "no rule in evidence")
    elif evidence.get("series"):
        rows = worst.read_trace(base / evidence["series"])
        found = worst.Worst(None, None, "series only")
    else:
        return {"ok": False, "problem": "the result has no trace or series in its evidence"}
    columns = recording.write(rows, found, out, name)
    return {
        "ok": True,
        "rrd": str(out),
        "columns": columns,
        "t": found.t,
        "label": found.label,
        "check_status": result.get("status"),  # the check's own word, not this recording's
    }
