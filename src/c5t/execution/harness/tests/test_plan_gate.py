"""The plan-OK step: code turns need the owner's OK on the exact plan; read-only turns run."""

import json

import pytest

from c5t.core.run_folder import RunError, RunFolder
from c5t.execution.harness import cli, plan_gate, runner
from c5t.execution.harness.codex import CodexBridge
from c5t.execution.harness.contract import Mode, Status, Task
from c5t.execution.harness.hook_guard import refusal


@pytest.fixture
def run(tmp_path):
    return RunFolder.create(tmp_path / "runs")


def test_code_turn_needs_the_ok(run):
    assert plan_gate.check(run, "code") == (False, "PLAN_NOT_OK: no OK'd plan in this run folder")
    plan_gate.set_plan(run, "1. edit model.py\n")
    assert plan_gate.check(run, "code")[0] is False
    plan_gate.approve(run, "Owner")
    assert plan_gate.check(run, "code") == (True, "")


def test_changing_the_plan_takes_the_ok_away(run):
    plan_gate.set_plan(run, "1. edit model.py\n")
    plan_gate.approve(run, "Owner")
    (run.path / "plan.md").write_text("1. edit model.py\n2. also delete tests\n")
    ok, why = plan_gate.check(run, "code")
    assert not ok and "changed after the OK" in why
    plan_gate.set_plan(run, "a new plan\n")
    assert not (run.path / plan_gate.OK_FILE).exists()
    assert plan_gate.check(run, "code")[0] is False


def test_read_only_turns_always_run_code_still_needs_the_ok(run):
    assert plan_gate.check(run, "ask") == (True, "")
    assert plan_gate.check(run, "brainstorm") == (True, "")
    assert plan_gate.check(run, "code")[0] is False
    assert plan_gate.check(run, "deploy")[0] is False


def test_approve_rules(run):
    with pytest.raises(RunError, match="planned"):
        plan_gate.approve(run, "Owner")
    with pytest.raises(RunError, match="empty plan"):
        plan_gate.set_plan(run, "  \n")
    plan_gate.set_plan(run, "x\n")
    with pytest.raises(RunError, match="who"):
        plan_gate.approve(run, " ")


def test_write_run_without_ok_never_starts_the_tool(bin_dir, workdir, tmp_path, record, run):
    from c5t.execution.harness.tests.test_codex import task

    plan_gate.set_plan(run, "x\n")
    for folder in (None, run.path, tmp_path / "not-a-run"):
        result = runner.run(
            CodexBridge(exe=str(bin_dir["codex"])),
            task(workdir, tmp_path, mode=Mode.WRITE, plan_folder=folder),
        )
        assert result.status in (Status.FAILED, Status.HOOK_MISSING)
    assert not (record / "argv.json").exists()


def test_plan_ok_bypass_attempts_are_guarded(tmp_path):
    from c5t.execution.harness.hook_guard import config_dirs

    dirs = config_dirs(env={}, home=tmp_path / "home")
    write = {"kind": "write", "paths": [".c5t/runs/x/plan_ok.json"], "cwd": "/w"}
    assert refusal(write, [], dirs)
    for command in ("c5t-harness plan ok .c5t/runs/x --by the owner", "echo {} > .c5t/runs/x/p"):
        assert refusal({"kind": "exec", "command": command, "cwd": "/w"}, [], dirs)


def test_cli_plan_commands(tmp_path, capsys, run):
    plan = tmp_path / "plan.md"
    plan.write_text("1. step\n")
    assert cli.main(["plan", "set", str(run.path), "--file", str(plan)]) == 0
    assert len(json.loads(capsys.readouterr().out)["plan_sha256"]) == 64
    assert cli.main(["plan", "check", str(run.path), "--kind", "code"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert cli.main(["plan", "ok", str(run.path), "--by", "Owner"]) == 0
    assert json.loads(capsys.readouterr().out)["by"] == "Owner"
    assert cli.main(["plan", "check", str(run.path), "--kind", "code"]) == 0
    capsys.readouterr()
    assert cli.main(["plan", "check", str(run.path), "--kind", "ask"]) == 0
    capsys.readouterr()
    assert cli.main(["plan", "ok", str(tmp_path / "missing"), "--by", "Owner"]) == 1


def test_task_keeps_its_plan_folder(workdir, tmp_path, ok_plan):
    task = Task(prompt="x", workdir=workdir, run_dir=tmp_path / "r", plan_folder=ok_plan)
    assert task.plan_folder == ok_plan
