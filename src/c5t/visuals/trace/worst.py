"""Finds where a trace breaks its rule worst: a limit on a signal, or a response deadline."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Worst:
    t: float | None  # time of the worst point; None when the rule never applied
    margin: float | None  # how far inside the rule (positive) or outside (negative)
    label: str


def read_trace(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _limit(rows: list[dict], rule: dict) -> Worst:
    """Signal must stay at or below `max` (and at or above `min`): margin = distance to it."""
    best: tuple[float, float] | None = None
    for row in rows:
        value = float(row[rule["signal"]])
        gaps = []
        if "max" in rule:
            gaps.append(float(rule["max"]) - value)
        if "min" in rule:
            gaps.append(value - float(rule["min"]))
        gap = min(gaps)
        if best is None or gap < best[1]:
            best = (float(row["t"]), gap)
    if best is None:
        return Worst(None, None, "empty trace")
    side = "inside" if best[1] >= 0 else "outside"
    return Worst(best[0], best[1], f"{rule['signal']} {side} its limit by {abs(best[1]):.4g}")


def _first(rows: list[dict], column: str, value: str) -> float | None:
    return next((float(r["t"]) for r in rows if r[column].strip() == value), None)


def _response(rows: list[dict], rule: dict) -> Worst:
    """After each trigger the response must come within `deadline_s`: margin = time left."""
    worst: Worst | None = None
    before = None
    want = str(rule["response_value"])
    for i, row in enumerate(rows):
        now = row[rule["trigger_column"]].strip() == str(rule["trigger_value"])
        hit = _first(rows[i:], rule["response_column"], want) if now and before is False else None
        before = now
        if hit is None:
            continue
        margin = rule["deadline_s"] - (hit - float(row["t"]))
        if worst is None or margin < worst.margin:
            late = "late" if margin < 0 else "early"
            worst = Worst(hit, margin, f"response {abs(margin):.3f} s {late} vs the deadline")
    return worst or Worst(None, None, "no trigger with a response in the trace")


def find(rows: list[dict], rule: dict) -> Worst:
    kinds = {"limit": _limit, "response": _response}
    if rule.get("kind") not in kinds:
        raise ValueError(f"rule kind must be one of {sorted(kinds)}")
    return kinds[rule["kind"]](rows, rule)
