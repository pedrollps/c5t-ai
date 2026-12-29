"""Every bridge run also writes one shared c5t.call.v1 line that points at its receipt."""

from pathlib import Path

from c5t.core import call_log, call_schema
from c5t.execution.harness import cli
from c5t.execution.harness.contract import Mode, Task


def _run(bin_dir, workdir, tmp_path, harness, *extra):
    return cli.main(
        [
            "run",
            harness,
            "--exe",
            str(bin_dir[harness]),
            "--workdir",
            str(workdir),
            "--run-dir",
            str(tmp_path / f"run-{harness}"),
            "--prompt",
            "review it",
            "--model",
            "m-1",
            "--call-log",
            str(tmp_path / "calls.jsonl"),
            *extra,
        ]
    )


def test_both_bridges_share_one_call_log(bin_dir, workdir, tmp_path, capsys):
    assert _run(bin_dir, workdir, tmp_path, "codex", "--role", "reviewer", "--run-id", "r1") == 0
    assert _run(bin_dir, workdir, tmp_path, "agy", "--intent", "I-7") == 0
    capsys.readouterr()
    path = tmp_path / "calls.jsonl"
    assert call_schema.check_file(path) == []
    codex, agy = call_log.read(path)
    assert codex["agent"] == "codex" and codex["role"] == "reviewer" and codex["run_id"] == "r1"
    assert agy["agent"] == "agy" and agy["intent_id"] == "I-7"
    for line in (codex, agy):
        assert line["source"] == "bridge" and line["status"] == "OK"
        assert line["response_sha256"] is not None
        assert line["detail"]["receipt_schema"] == "c5t.harness.run.v1"
        receipt = Path(line["detail"]["receipt"])
        assert receipt.is_file() and line["detail"]["receipt_sha256"]
    assert codex["usage"]["source"] in ("cli", "none")


def test_not_ok_run_has_no_answer_hash(bin_dir, workdir, tmp_path, capsys, scenario):
    scenario("error")
    assert _run(bin_dir, workdir, tmp_path, "agy") == 1
    capsys.readouterr()
    [line] = call_log.read(tmp_path / "calls.jsonl")
    assert line["status"] == "FAILED" and line["response_sha256"] is None


def test_missing_tool_still_writes_the_line(workdir, tmp_path):
    from c5t.execution.harness.cli import make_bridge
    from c5t.execution.harness.runner import run

    task = Task(prompt="x", workdir=workdir, run_dir=tmp_path / "r", mode=Mode.READ_ONLY)
    result = run(make_bridge("codex", str(tmp_path / "nope")), task)
    assert result.status == "NOT_INSTALLED"
    [line] = call_log.read(tmp_path / "r" / "calls.jsonl")
    assert line["status"] == "NOT_INSTALLED" and line["exit_code"] is None


def test_bad_role_is_a_task_problem(workdir, tmp_path):
    task = Task(prompt="x", workdir=workdir, run_dir=tmp_path, role="boss")
    assert any("role" in p for p in task.problems())


def test_unwritable_call_log_is_a_problem_not_a_crash(bin_dir, workdir, tmp_path):
    from c5t.execution.harness.cli import make_bridge
    from c5t.execution.harness.runner import run

    blocker = tmp_path / "file"
    blocker.write_text("")
    task = Task(
        prompt="x",
        workdir=workdir,
        run_dir=tmp_path / "r",
        call_log=blocker / "calls.jsonl",
    )
    result = run(make_bridge("codex", str(bin_dir["codex"])), task)
    assert result.ok and any("call log not written" in p for p in result.problems)


def test_bridge_status_words_are_the_shared_ones():
    from c5t.core.call_record import STATUSES
    from c5t.execution.harness.contract import Status

    assert tuple(s.value for s in Status) == STATUSES
