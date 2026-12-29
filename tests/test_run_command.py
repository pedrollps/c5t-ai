"""The declared test command runs as argv, never through a shell."""

from __future__ import annotations

import sys
from pathlib import Path

from c5t.verification.loop.intent import run_command


def test_quoted_interpreter_runs_without_a_shell(tmp_path: Path) -> None:
    command = f'"{sys.executable}" -c "import sys; sys.exit(0)" && echo not-a-shell'
    completed = run_command(command, tmp_path)
    assert completed.returncode == 0
    assert "not-a-shell" not in completed.stdout


def test_empty_command_is_rejected_without_starting_a_process(tmp_path: Path) -> None:
    completed = run_command("   ", tmp_path)
    assert completed.returncode == 2
    assert "empty command" in completed.stderr
