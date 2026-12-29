"""Command line: list, task, check (JSON result) and selftest exit codes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from c5t.verification.bugbench import cli
from c5t.verification.bugbench.bench import Bench

SRC = Path(__file__).resolve().parents[4]


def test_list_and_task(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--root", str(root), "list"]) == 0
    assert "BUG-5" in json.loads(capsys.readouterr().out)
    assert cli.main(["--root", str(root), "task", "BUG-2"]) == 0
    assert "test_discrete_pole" in capsys.readouterr().out
    assert cli.main(["--root", str(root), "task", "BUG-0"]) == 2


def test_check_prints_json(root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lock = Bench(root=root).criteria().sha256
    args = [
        "--root",
        str(root),
        "check",
        "BUG-4",
        "--diff",
        str(root / "fixes" / "BUG-4.diff"),
        "--author",
        "codex-worker",
        "--state",
        str(tmp_path / "s"),
        "--criteria-lock",
        lock,
    ]
    assert cli.main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS" and out["evidence"]["author"] == "codex-worker"
    assert (
        cli.main(
            [
                "--root",
                str(root),
                "check",
                "BUG-9",
                "--diff",
                str(root / "fixes" / "BUG-4.diff"),
                "--author",
                "w",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["reason"].startswith("input error")


def test_check_reports_missing_git(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)
    args = [
        "--root",
        str(root),
        "check",
        "BUG-1",
        "--diff",
        str(root / "fixes" / "BUG-1.diff"),
        "--author",
        "w",
    ]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["reason"] == "tool_missing: git is not installed"


def test_selftest_exit_codes(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--root", str(root), "selftest"]) == 0
    assert all(json.loads(line)["ok"] for line in capsys.readouterr().out.splitlines())
    (root / "fixes" / "BUG-1.diff").write_text(
        (root / "mutants" / "wrong-fix.diff").read_text("utf-8"), encoding="utf-8"
    )
    assert cli.main(["--root", str(root), "selftest"]) == 1


def test_module_entry(root: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "c5t.verification.bugbench", "--root", str(root), "list"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
    )
    assert done.returncode == 0 and "BUG-1" in done.stdout
