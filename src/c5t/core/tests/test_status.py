"""Tests for the short project status the router reads."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from c5t.core import call_record, status
from c5t.core.call_log import CallLog
from c5t.core.cli import main
from c5t.core.run_folder import RunFolder

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "PATH": "/usr/bin:/bin",
}


def test_empty_folder(tmp_path: Path) -> None:
    out = status.status(tmp_path)
    assert out["git"] is None and out["runs"] == {"total": 0, "open": 0, "latest": None}
    assert out["latest_calls"] is None


def test_runs_and_calls(tmp_path: Path) -> None:
    root = tmp_path / ".c5t" / "runs"
    old = RunFolder.create(root, "I-1")
    for to in ("planned", "plan_ok", "running", "done"):
        old.move(to)
    new = RunFolder.create(root, "I-2")
    usage = call_record.usage("cli", input_tokens=40, output_tokens=2)
    rec = call_record.build(
        source="bridge",
        kind="run",
        agent="codex",
        status="FAILED",
        request_sha256="a" * 64,
        usage_counts=usage,
    )
    CallLog(new.calls).append(rec)
    out = status.status(tmp_path)
    assert out["runs"]["total"] == 2 and out["runs"]["open"] == 1
    assert out["runs"]["latest"]["id"] == new.id and out["runs"]["latest"]["intent_id"] == "I-2"
    calls = out["latest_calls"]
    assert calls["last_status"] == "FAILED" and calls["failed_recent"] == 1
    assert calls["tokens_by_agent"] == {"codex": 42} and calls["chain_ok"] is True
    assert len(json.dumps(out)) < 2000


def test_unreadable_run_is_reported(tmp_path: Path) -> None:
    run = RunFolder.create(tmp_path / ".c5t" / "runs")
    run.state_file.write_text("x")
    assert status.status(tmp_path)["runs"]["latest"]["state"] == "unreadable"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_git_part(tmp_path: Path) -> None:
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, env=GIT_ENV)  # noqa: S607
    (tmp_path / "new.py").write_text("")
    git = status.git_state(tmp_path)
    assert git is not None and git["branch"] == "main" and git["changed_files"] == 1


def test_cli_run_and_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = ["--root", str(tmp_path)]
    assert main(["run", "new", *root, "--intent", "I-9"]) == 0
    run_id = json.loads(capsys.readouterr().out)["id"]
    assert main(["run", "show", run_id, *root]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "created"
    assert main(["run", "show", "20260101-000000-abcdef", *root]) == 1
    capsys.readouterr()
    assert main(["status", "--json", *root]) == 0
    assert json.loads(capsys.readouterr().out)["runs"]["latest"]["id"] == run_id


def test_cli_tokens(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "calls.jsonl"
    rec = call_record.build(
        source="proxy",
        kind="proxy",
        agent="router",
        status="OK",
        request_sha256="a" * 64,
        usage_counts=call_record.usage("proxy", input_tokens=5),
    )
    CallLog(path).append(rec)
    assert main(["calls", "tokens", str(path), "--by", "agent"]) == 0
    assert json.loads(capsys.readouterr().out)["totals"]["router"]["input_tokens"] == 5
    assert main(["calls", "tokens", str(tmp_path / "missing")]) == 1
