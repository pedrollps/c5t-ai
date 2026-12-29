"""Tests for the night shift: only OK'd plans run, the window is kept, the report says what ran."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from c5t.core.run_folder import RunError, RunFolder
from c5t.execution.harness import nightshift, plan_gate
from c5t.execution.harness.contract import Mode, RunResult, Status, Task


def _planned(root: Path, text: str = "1. change model.py\n", ok: bool = True) -> RunFolder:
    run = RunFolder.create(root)
    plan_gate.set_plan(run, text)
    if ok:
        plan_gate.approve(run, "Owner")
    return run


class FakeLaunch:
    """Each run takes `seconds` on the fake clock."""

    def __init__(self, seconds: float = 3000.0) -> None:
        self.tasks: list[tuple[str, Task]] = []
        self.now, self.seconds = 0.0, seconds

    def clock(self) -> float:
        return self.now

    def __call__(self, bridge: str, task: Task) -> RunResult:
        self.tasks.append((bridge, task))
        self.now += self.seconds
        return RunResult(
            Status.OK, "\nChanged model.py, tests pass.\n", {}, task.run_dir / "r.json"
        )


def test_add_needs_an_ok_plan_a_name_and_a_known_tool(tmp_path: Path) -> None:
    root = tmp_path / "runs"
    with pytest.raises(RunError, match="PLAN"):
        nightshift.add(_planned(root, ok=False), nightshift.Entry("codex", added_by="Owner"))
    run = _planned(root)
    with pytest.raises(RunError, match="who"):
        nightshift.add(run, nightshift.Entry("codex"))
    with pytest.raises(RunError, match="bridge"):
        nightshift.add(run, nightshift.Entry("other", added_by="Owner"))
    assert nightshift.add(run, nightshift.Entry("codex", added_by="Owner"))["queued"] == run.id
    assert [r.id for r, _ in nightshift.queue(root)] == [run.id]


def test_night_runs_ok_plans_in_write_mode_and_keeps_the_window(tmp_path: Path) -> None:
    root, work = tmp_path / "runs", tmp_path / "work"
    work.mkdir()
    first, second, changed = _planned(root), _planned(root), _planned(root)
    for run in (first, second, changed):
        nightshift.add(run, nightshift.Entry("codex", "qwen", timeout_s=3000, added_by="Owner"))
    launch = FakeLaunch()
    lines = nightshift.run_night(root, work, hours=1.5, launch=launch, clock=launch.clock)
    by_id = {ln.run_id: ln for ln in lines}
    assert by_id[first.id].status == "OK"
    assert by_id[first.id].summary == "Changed model.py, tests pass."
    assert by_id[changed.id].status == "WAITING"
    assert by_id[second.id].status == "WAITING"  # 3000 s would end past the window
    bridge, task = launch.tasks[0]
    assert bridge == "codex" and task.mode is Mode.WRITE and task.plan_folder == first.path
    assert task.prompt.startswith("1. change") and task.model == "qwen"
    assert [r.id for r, _ in nightshift.queue(root)] == [second.id, changed.id]  # first is done


def test_a_changed_plan_does_not_run(tmp_path: Path) -> None:
    root, work = tmp_path / "runs", tmp_path / "work"
    work.mkdir()
    run = _planned(root)
    nightshift.add(run, nightshift.Entry("codex", added_by="Owner"))
    plan_gate.set_plan(run, "2. a different plan after the OK\n")
    launch = FakeLaunch()
    lines = nightshift.run_night(root, work, hours=8, launch=launch, clock=launch.clock)
    assert lines[0].status == "PLAN_NOT_OK" and not launch.tasks


def test_report_lists_every_run(tmp_path: Path) -> None:
    lines = [nightshift.Line("r1", "OK", "done", "r1.json"), nightshift.Line("r2", "WAITING", "x")]
    path = nightshift.report(tmp_path, lines, datetime(2026, 12, 24, tzinfo=UTC))
    text = path.read_text("utf-8")
    assert path.name == "night-2026-12-24.md"
    assert "1 ran, 1 did not start" in text and "judge" in text and "- r2: WAITING" in text
    assert json.loads(path.with_suffix(".json").read_text("utf-8"))[0]["receipt"] == "r1.json"


def test_cli_add_and_list(tmp_path: Path, capsys) -> None:
    from c5t.execution.harness.cli import main

    root = tmp_path / "runs"
    run = _planned(root)
    assert main(["night", "add", str(run.path), "--bridge", "codex", "--by", "Owner"]) == 0
    capsys.readouterr()
    assert main(["night", "list", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["queued"][0]["run"] == run.id
    bad = _planned(root, ok=False)
    assert main(["night", "add", str(bad.path), "--bridge", "agy", "--by", "Owner"]) == 1
    work = tmp_path / "work"
    work.mkdir()
    assert main(["night", "run", str(root), "--workdir", str(work), "--hours", "0"]) == 0
    assert list(root.glob("night-*.md"))  # with a zero window nothing starts, report still made
