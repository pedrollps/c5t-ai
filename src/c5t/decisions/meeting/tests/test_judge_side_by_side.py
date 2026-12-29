"""The judge checks side by side and gives the same verdict, in the same order, as one at a time."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from c5t.decisions.meeting import machine_calls, stage_handoff, stage_run
from c5t.decisions.meeting.plan_stage import REQUIREMENTS, Stage

DRAFTS = {
    "R-A": 'check = "x.one"\ninput = "a.json"\nneeds = ["R-C"]\n',
    "R-C": 'check = "x.one"\ninput = "c.json"\n',
    "R-B": 'check = "x.one"\n[inputs]\nsim = "b-sim.json"\ncar = "b-fail.json"\n',
    "R-D": 'check = "x.one"\ninput = "d.json"\nneeds = ["R-B"]\n',
    "R-E": 'check = "x.one"\ninput = "e.json"\n',
}


@pytest.fixture
def slow_runs(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Each check takes 0.2 s; counts how many ran at the same moment."""
    lock, seen = threading.Lock(), {"now": 0, "most": 0}

    def run(argv, folder, tool=None):
        with lock:
            seen["now"] += 1
            seen["most"] = max(seen["most"], seen["now"])
        time.sleep(0.2)
        with lock:
            seen["now"] -= 1
        status = "FAIL" if argv[-1].endswith("fail.json") else "PASS"
        return {
            "machine": "verification",
            "argv": argv,
            "exit": 0,
            "status": status,
            "stderr_tail": "",
        }

    monkeypatch.setattr(machine_calls, "run", run)
    return seen


def _verdict(tmp_path: Path, name: str) -> dict:
    stage = Stage(tmp_path / name, "P1")
    stage.open("Do the parts hold?", "owner")
    stage.goto(REQUIREMENTS, "owner")
    for req, text in DRAFTS.items():
        stage.draft(req, "qwen", text)
        stage.reason(req, "owner", "judgment", "mine")
        stage.lock(req, "owner")
    stage.make_plan("owner")
    stage_handoff.write_handoff(stage)
    stage.approve_plan("owner", stage_handoff.plan_sha256(stage))
    return stage_run.judge(stage, "owner")


def _rows(verdict: dict) -> list[tuple]:
    return [(r["id"], r["source"], r["status"], r.get("why", "")) for r in verdict["judged"]]


def test_same_verdict_and_order_side_by_side(tmp_path, slow_runs, monkeypatch) -> None:
    monkeypatch.setenv(stage_run.WORKERS_ENV, "1")
    start = time.perf_counter()
    serial = _verdict(tmp_path, "serial")
    serial_s = time.perf_counter() - start
    assert slow_runs["most"] == 1
    monkeypatch.setenv(stage_run.WORKERS_ENV, "4")
    start = time.perf_counter()
    parallel = _verdict(tmp_path, "parallel")
    parallel_s = time.perf_counter() - start
    assert slow_runs["most"] > 1
    assert _rows(parallel) == _rows(serial)
    assert parallel["met"] is serial["met"] is False
    d = next(r for r in parallel["judged"] if r["id"] == "R-D")
    assert d["why"] == "needs ['R-B'] met first"  # R-B's car log failed, so R-D waits
    a = next(r for r in parallel["judged"] if r["id"] == "R-A")
    assert a["status"] == "PASS"  # R-C ran in an earlier group and passed
    assert parallel_s < serial_s


def test_workers_setting(monkeypatch) -> None:
    monkeypatch.setenv(stage_run.WORKERS_ENV, "3")
    assert stage_run.workers() == 3
    for bad in ("0", "x", ""):
        monkeypatch.setenv(stage_run.WORKERS_ENV, bad)
        assert 1 <= stage_run.workers() <= 4
