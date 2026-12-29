"""Runs a c5t check command with JSON on stdin and returns its JSON, for the notebooks."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


def run_check(argv: list[str], data: dict, cwd: Path, timeout_s: float = 120.0) -> dict:
    """The check's JSON answer, or {"status": "ERROR", "reason": ...} when it can't run."""
    try:
        done = subprocess.run(  # noqa: S603 - argv chosen by the notebook, no shell
            argv,
            input=json.dumps(data),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "ERROR", "reason": f"could not run {argv[0]}: {exc}"}
    try:
        return json.loads(done.stdout)
    except ValueError:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
        return {"status": "ERROR", "reason": tail[0][:300]}


def read_csv_columns(path: Path) -> dict[str, list[float]]:
    """A numeric CSV as columns (the series a check saved)."""
    lines = path.read_text("utf-8").splitlines()
    head = lines[0].split(",")
    cols: dict[str, list[float]] = {h: [] for h in head}
    for line in lines[1:]:
        for h, v in zip(head, line.split(","), strict=True):
            cols[h].append(float(v))
    return cols
