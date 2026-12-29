"""Night shift: runs queued run folders whose plan the owner OK'd, one at a time, then a report.

- Queue: a run folder joins with `c5t-harness night add` (the owner's step, like the plan OK); the
  entry says which tool, model and time limit. Only runs whose plan OK still matches plan.md
  start, in write mode, under the scope hook, exactly as a day run would.
- Window: the shift stops starting runs when the next one could not finish before the end of
  the window; those wait for the next night.
- Report: night-<date>.md and .json in the runs folder, one line per run (status, first line of
  the answer, receipt). Nothing here is a verdict: the judge still has to check each run.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from c5t.core.run_folder import RunError, RunFolder, all_runs

from . import plan_gate
from .contract import Mode, RunResult, Task

NIGHT_FILE = "night.json"
BRIDGES = ("codex", "agy")  # the tools c5t-harness run can drive


@dataclass(frozen=True)
class Entry:
    bridge: str
    model: str | None = None
    timeout_s: float = 3600.0
    added_by: str = ""


@dataclass
class Line:
    run_id: str
    status: str
    summary: str
    receipt: str = ""


def add(run: RunFolder, entry: Entry) -> dict:
    """Queue a run for tonight (needs the plan OK'd now, and a person's name)."""
    if entry.bridge not in BRIDGES:
        raise RunError(f"bridge must be one of {BRIDGES}")
    if not entry.added_by.strip():
        raise RunError("say who queues the run")
    ok, why = plan_gate.check(run, "code")
    if not ok:
        raise RunError(why)
    (run.path / NIGHT_FILE).write_text(
        json.dumps(asdict(entry), indent=2), encoding="utf-8", newline="\n"
    )
    run.log("night_queued", **asdict(entry))
    return {"queued": run.id, **asdict(entry)}


def queue(root: Path) -> list[tuple[RunFolder, Entry]]:
    out = []
    for run in all_runs(root):
        path = run.path / NIGHT_FILE
        if path.is_file() and not (run.path / "night" / "done.json").is_file():
            out.append((run, Entry(**json.loads(path.read_text("utf-8")))))
    return out


def run_night(
    root: Path,
    workdir: Path,
    hours: float,
    launch: Callable[[str, Task], RunResult],
    clock: Callable[[], float] = time.monotonic,
) -> list[Line]:
    """Run the queue inside a window of `hours`; returns one report line per queued run."""
    end, lines = clock() + hours * 3600, []
    for run, entry in queue(root):
        lines.append(_one(run, entry, workdir, end, launch, clock))
    return lines


def _one(run, entry, workdir, end, launch, clock) -> Line:
    if clock() + entry.timeout_s > end:
        return Line(run.id, "WAITING", "not enough time left tonight; stays queued")
    ok, why = plan_gate.check(run, "code")
    if not ok:
        return Line(run.id, "PLAN_NOT_OK", why)
    task = Task(
        prompt=(run.path / "plan.md").read_text("utf-8"),
        workdir=workdir,
        run_dir=run.path / "night",
        mode=Mode.WRITE,
        model=entry.model,
        timeout_s=entry.timeout_s,
        role="author",
        run_id=run.id,
        plan_folder=run.path,
    )
    task.run_dir.mkdir(exist_ok=True)
    result = launch(entry.bridge, task)
    first = next((ln for ln in result.answer.splitlines() if ln.strip()), "")
    line = Line(run.id, result.status.value, first[:200], str(result.receipt_path or ""))
    (task.run_dir / "done.json").write_text(
        json.dumps(asdict(line), indent=2), encoding="utf-8", newline="\n"
    )
    run.log("night_done", status=line.status)
    return line


def report(root: Path, lines: list[Line], when: datetime | None = None) -> Path:
    """Write the morning report next to the run folders; returns the .md path."""
    when = when or datetime.now(UTC)
    stem = root / f"night-{when:%Y-%m-%d}"
    ran = [ln for ln in lines if ln.status not in ("WAITING", "PLAN_NOT_OK")]
    text = [
        f"# Night shift {when:%Y-%m-%d}",
        "",
        f"{len(ran)} ran, {len(lines) - len(ran)} did not start. Not verified yet: the judge "
        "checks each run before anything counts.",
        "",
    ]
    text += [f"- {ln.run_id}: {ln.status}. {ln.summary}" for ln in lines]
    stem.with_suffix(".json").write_text(
        json.dumps([asdict(ln) for ln in lines], indent=2), encoding="utf-8", newline="\n"
    )
    stem.with_suffix(".md").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
    return stem.with_suffix(".md")
