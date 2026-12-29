"""The gateway preflight: refused without an OK'd plan, refused when memory's brake is on."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from c5t.core.run_folder import RunFolder
from c5t.execution.harness import cli, guard, plan_gate

pytest.importorskip("c5t.memory.store", reason="memory is asked through its own command")


@pytest.fixture
def run(tmp_path):
    run = RunFolder.create(tmp_path / "runs")
    plan_gate.set_plan(run, "1. tune the re-engage threshold\n")
    plan_gate.approve(run, "Owner")
    return run


def _memory(tmp_path, fails: int) -> str:
    cfg = tmp_path / "memory.toml"
    cfg.write_text('[memory]\ndb = "db/m.db"\nreceipts = "db/r.jsonl"\n', "utf-8")
    for n in range(fails):
        diff = tmp_path / f"try{n}.diff"
        diff.write_text(f"+ threshold = {n}\n", "utf-8")
        error = tmp_path / f"err{n}.txt"
        error.write_text(f"re-engage late by 0.{n} s\n", "utf-8")
        subprocess.run(
            [
                sys.executable,
                "-m",
                guard.SESSION,
                "--config",
                str(cfg),
                "record",
                "--intent",
                "I",
                "--diff-file",
                str(diff),
                "--outcome",
                "fail",
                "--error-file",
                str(error),
            ],
            check=False,
            capture_output=True,  # the third fail answers exit 1: brake on
        )
    return str(cfg)


def test_ok_plan_and_no_brake_runs(tmp_path, run) -> None:
    assert guard.check(run.path, _memory(tmp_path, 2), "I") == (True, "")
    assert guard.check(run.path) == (True, "")


def test_brake_after_three_fails(tmp_path, run, capsys) -> None:
    cfg = _memory(tmp_path, 3)
    ok, why = guard.check(run.path, cfg, "I")
    assert not ok and why.startswith("BRAKE")
    assert cli.main(["guard", str(run.path), "--memory-config", cfg, "--intent", "I"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_no_plan_or_no_memory_answer(tmp_path, run, monkeypatch) -> None:
    assert guard.check(tmp_path / "nowhere")[1].startswith("PLAN_NOT_OK")
    empty = RunFolder.create(tmp_path / "other")
    assert guard.check(empty.path)[1].startswith("PLAN_NOT_OK")
    assert guard.brake(str(tmp_path / "missing.toml"), "I").startswith("memory could not")

    class Done:
        returncode, stdout = 0, "not json"

    monkeypatch.setattr(guard.subprocess, "run", lambda *a, **k: Done())
    assert guard.brake("x", "I") == "memory gave no answer about the brake"
