"""Validate each archived lab result and match it to exactly one resource ledger row."""

from __future__ import annotations

import json
import math
from itertools import product
from pathlib import Path
from typing import Any

TASKS = {
    "emps": ("mm", ("test",)),
    "tanks": ("V", ("test",)),
    "silverbox": ("mV", ("multisine", "arrow_full", "arrow_no_extrapolation")),
}
ARMS = ("plain", "c5t")
EXPECTED = {f"{task}-{arm}-r{rep}": task for task, arm, rep in product(TASKS, ARMS, range(1, 4))}


def _number(value: Any, field: str, *, count: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{field} must be numeric")
    if value < 0 or not math.isfinite(value) or (count and not isinstance(value, int)):
        raise ValueError(f"invalid {field}: {value}")
    return value


def _ledger(raw: bytes) -> dict[str, dict]:
    rows = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        name = row["run"]
        if name not in EXPECTED or name in rows:
            raise ValueError(f"unexpected or duplicate run {name}")
        for field in ("tool_uses", "tokens", "minutes"):
            _number(row[field], f"{name} {field}", count=field != "minutes")
        rows[name] = row
    return rows


def _reason(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _scores(name: str, raw: bytes) -> dict[str, float | None]:
    grade = json.loads(raw)
    task = EXPECTED[name]
    unit, metrics = TASKS[task]
    if grade["task"] != task or grade["unit"] != unit or set(grade["tests"]) != set(metrics):
        raise ValueError(f"{name}: task, units or test set differs from the protocol")
    scores: dict[str, float | None] = {}
    for metric, entry in grade["tests"].items():
        if "error" in entry:
            if "rmse" in entry or not _reason(entry["error"]):
                raise ValueError(f"{name}: invalid failure for {metric}")
            scores[metric] = None
        else:
            scores[metric] = _number(entry["rmse"], f"{name} {metric}")
    return scores


def read_archive(root: Path) -> tuple[dict[str, bytes], dict[str, dict], list[str]]:
    """Read each input once. A grader error counts as an outcome and never as zero RMSE."""
    files = {"ledger.jsonl": (root / "ledger.jsonl").read_bytes()}
    ledger = _ledger(files["ledger.jsonl"])
    grades = {p.parent.name: p for p in (root / "deliveries").glob("*/grade.json")}
    extra = grades.keys() - EXPECTED.keys()
    if extra:
        raise ValueError(f"unexpected deliveries: {sorted(extra)}")
    rows, missing = {}, []
    for name in EXPECTED:
        if name not in ledger or name not in grades:
            missing.append(name)
            continue
        path = grades[name]
        raw = path.read_bytes()
        files[path.relative_to(root).as_posix()] = raw
        rows[name] = {**ledger[name], "scores": _scores(name, raw)}
    return files, rows, missing
