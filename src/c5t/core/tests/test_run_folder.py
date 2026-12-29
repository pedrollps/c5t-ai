"""Tests for run folders: layout, state moves, the run log, many writers."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from c5t.core import run_folder
from c5t.core.run_folder import RunError, RunFolder


def test_create_lays_out_the_folder(tmp_path: Path) -> None:
    criteria = tmp_path / "criteria.toml"
    criteria.write_text("tolerance = 0.05\n")
    run = RunFolder.create(tmp_path / "runs", "I-3", criteria)
    names = sorted(p.name for p in run.path.iterdir())
    assert names == ["criteria.toml", "evidence", "plan.md", "review.md", "run.json", "run.log"]
    state = run.state()
    assert state["state"] == "created" and state["intent_id"] == "I-3"
    assert len(state["criteria"]["sha256"]) == 64
    assert run.events()[0]["event"] == "run_created"


def test_state_moves_follow_the_rules(tmp_path: Path) -> None:
    run = RunFolder.create(tmp_path)
    for to in ("planned", "plan_ok", "running", "done"):
        run.move(to, by="test")
    assert [h["state"] for h in run.state()["history"]][-1] == "done"
    with pytest.raises(RunError, match="can't go"):
        run.move("running")
    other = RunFolder.create(tmp_path)
    with pytest.raises(RunError, match="can't go"):
        other.move("running")  # no plan OK yet


def test_open_and_bad_ids(tmp_path: Path) -> None:
    run = RunFolder.create(tmp_path)
    assert RunFolder.open(tmp_path, run.id).state()["id"] == run.id
    with pytest.raises(RunError, match="not a run id"):
        RunFolder.open(tmp_path, "../etc")
    with pytest.raises(RunError, match="no run folder"):
        RunFolder.open(tmp_path, "20260101-000000-abcdef")
    run.state_file.write_text("{}")
    with pytest.raises(RunError, match="no known state"):
        run.state()
    run.state_file.write_text("garbage")
    with pytest.raises(RunError, match="unreadable"):
        run.state()


def test_log_from_many_threads(tmp_path: Path) -> None:
    run = RunFolder.create(tmp_path)
    threads = [threading.Thread(target=lambda i=i: run.log("tick", n=i)) for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ticks = [e for e in run.events() if e["event"] == "tick"]
    assert sorted(e["n"] for e in ticks) == list(range(20))
    (run.path / "run.log").open("a").write("not json\n")
    assert len(run.events()) == 21


def test_runs_root_and_listing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("C5T_RUNS_DIR", raising=False)
    assert run_folder.runs_root(tmp_path) == tmp_path / ".c5t" / "runs"
    monkeypatch.setenv("C5T_RUNS_DIR", str(tmp_path / "elsewhere"))
    assert run_folder.runs_root(tmp_path) == tmp_path / "elsewhere"
    assert run_folder.runs_root(tmp_path, "x") == Path("x")
    assert run_folder.all_runs(tmp_path / "none") == []
    first = RunFolder.create(tmp_path / "r")
    (tmp_path / "r" / "junk").mkdir()
    assert [r.id for r in run_folder.all_runs(tmp_path / "r")] == [first.id]
    assert json.loads(first.state_file.read_text("utf-8"))["id"] == first.id


def test_identity_and_transition_fields(tmp_path):
    run = RunFolder.create(tmp_path)
    for name in (str(run.path), "../" + run.id, run.id + "\n"):
        with pytest.raises(RunError):
            RunFolder.open(tmp_path / "other", name)
    with pytest.raises(RunError):
        run.move("planned", state="done")
    assert run.state()["state"] == "created"
    run.state_file.write_text(json.dumps(run.state() | {"id": "other"}))
    with pytest.raises(RunError):
        run.state()


def test_linked_run(tmp_path):
    run = RunFolder.create(tmp_path / "real")
    import os

    link = tmp_path / run.id
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(run.path), str(link))
        assert link.is_junction()
    else:
        link.symlink_to(run.path, target_is_directory=True)
    with pytest.raises(RunError):
        RunFolder.open(tmp_path, run.id)
    assert not run_folder.all_runs(tmp_path)
