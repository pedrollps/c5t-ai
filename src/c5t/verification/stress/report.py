"""Writes the stress report as JSON (for machines) and Markdown (for the owner)."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from c5t.verification.stress.run import CaseResult
from c5t.verification.stress.verdict import Status


def write(results: list[CaseResult], verdict: Status, profile: str, out: Path) -> Path:
    """Write report.json and report.md into out; return the Markdown path."""
    out.mkdir(parents=True, exist_ok=True)
    false_passes = [r.id for r in results if r.false_pass]
    data = {
        "verdict": str(verdict),
        "profile": profile,
        "false_passes": false_passes,
        "cases": [asdict(r) | {"outcome": str(r.outcome)} for r in results],
    }
    (out / "report.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [f"# c5t stress: {verdict} ({profile})", ""]
    if false_passes:
        lines += ["**False PASS (worst kind):** " + ", ".join(false_passes), ""]
    lines += ["| Case | Stage | Outcome | Detail |", "|---|---|---|---|"]
    lines += [f"| {r.id} | {r.stage} | {r.outcome} | {r.detail} |" for r in results]
    md = out / "report.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return md
