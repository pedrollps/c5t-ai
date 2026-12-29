"""Tests for starting worker CLIs: no shell, failures, timeouts, env, preflight."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from c5t.execution.gateway.config import CommandEntry
from c5t.execution.gateway.tests.conftest import FAKE
from c5t.execution.gateway.workers import CliLauncher, label, make_launcher

TEMPLATE = (sys.executable, FAKE, "--model", "{model}", "{prompt}")


def _launcher(tmp_path: Path, timeout: float = 5, env=None) -> CliLauncher:
    entry = CommandEntry("fake", TEMPLATE)
    return CliLauncher(entry, tmp_path, timeout, env)


def test_prompt_is_one_argv_element_without_a_shell(tmp_path: Path) -> None:
    nasty = 'say "hi"; $(rm -rf /) && echo `x` {model}'
    argv = _launcher(tmp_path).argv("big", nasty)
    assert argv[-1] == nasty
    assert argv[3] == "big"
    result = _launcher(tmp_path).run("big", nasty)
    assert result.ok
    assert result.text == f"worker big: {nasty}"


def test_model_placeholder_inside_an_element(tmp_path: Path) -> None:
    entry = CommandEntry("x", ("tool", "--model=provider/{model}", "{prompt}"))
    assert CliLauncher(entry, tmp_path, 1).argv("m1", "p") == ["tool", "--model=provider/m1", "p"]


def test_failure_keeps_output_and_stderr(tmp_path: Path) -> None:
    result = _launcher(tmp_path).run("small", "please FAIL")
    assert not result.ok
    assert result.exit_code == 3
    assert result.text == "partial output"
    assert "something broke" in result.error


def test_missing_command(tmp_path: Path) -> None:
    entry = CommandEntry("none", ("no-such-cli-c5t", "{prompt}"))
    result = CliLauncher(entry, tmp_path, 1).run("m", "p")
    assert not result.ok and result.error == "command not found: no-such-cli-c5t"


def test_timeout(tmp_path: Path) -> None:
    result = _launcher(tmp_path, timeout=0.5).run("m", "SLEEP")
    assert result.timed_out and not result.ok and result.exit_code is None


def test_env_extra_reaches_the_worker(tmp_path: Path) -> None:
    result = _launcher(tmp_path, env={"FAKE_EXTRA": "hello"}).run("m", "ENV")
    assert result.text == "hello"


def test_worker_runs_are_marked_for_the_pi_extension(tmp_path: Path) -> None:
    entry = CommandEntry(
        "env", (sys.executable, "-c", "import os; print(os.environ['C5T_WORKER'])", "{prompt}")
    )
    assert CliLauncher(entry, tmp_path, 5).run("m", "x").text == "1"


def test_make_launcher_and_label(tmp_path: Path) -> None:
    entry = CommandEntry("cloud", TEMPLATE, label="Cloud", model="large")
    assert make_launcher(entry, tmp_path, 1).name == "cloud"
    assert label(entry, "looks fine") == "Cloud [LARGE]\n\nlooks fine"
    plain = CommandEntry("agy", TEMPLATE, label="AGY")
    assert label(plain, "ok") == "AGY\n\nok"


def test_unknown_launcher_kind(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown launcher kind"):
        make_launcher(CommandEntry("x", TEMPLATE, kind="rpc"), tmp_path, 1)


def test_preflight(tmp_path: Path) -> None:
    from c5t.execution.gateway.workers import preflight

    assert preflight((), tmp_path) == ""
    assert preflight((sys.executable, "-c", "pass"), tmp_path) == ""
    assert "exit 3" in preflight((sys.executable, "-c", "raise SystemExit(3)"), tmp_path)
    assert "did not run" in preflight((str(tmp_path / "missing"),), tmp_path)
