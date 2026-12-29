"""Test gate coverage, including coverage command parallel outside xdist."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from c5t.verification.loop import gate


def _profile() -> gate.Profile:
    return gate.Profile(
        "test",
        "c5t",
        "absolute",
        True,
        "main",
        {},
        (),
        (),
        frozenset(),
    )


def test_coverage_command_parallel_outside_xdist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    command = gate.coverage_command(_profile(), tmp_path)
    assert command[:3] == [gate.sys.executable, "-m", "pytest"]
    assert "-n" in command
    assert command[command.index("-n") + 1] == "6"
    assert "--dist" in command
    assert command[command.index("--dist") + 1] == "loadgroup"
    assert "--cov=c5t" in command
    assert str(tmp_path / "coverage.json") in " ".join(command)
    assert str(tmp_path / "coverage.xml") in " ".join(command)


def test_coverage_command_serial_inside_xdist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    command = gate.coverage_command(_profile(), tmp_path)
    assert "-n" not in command
    assert "--dist" not in command
    assert "--cov=c5t" in command


@pytest.mark.parametrize("return_code", [1, 2, 127])
def test_gate_blocks_when_the_test_run_fails_or_never_finishes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, return_code: int
) -> None:
    """total_coverage is advisory, so a red (1) or killed (127) suite used to leave PASS."""
    profile = replace(_profile(), advisory=frozenset({"total_coverage"}))
    monkeypatch.setattr(gate, "load_profile", lambda *_a: profile)
    monkeypatch.setattr(gate, "_missing_tools", lambda _p: [])
    monkeypatch.setattr(gate, "fixed_commands", lambda _p: ())
    monkeypatch.setattr(gate, "lizard_metrics", lambda *_a: (gate.Check("lizard", "pass"), ()))
    monkeypatch.setattr(gate, "complexipy_metrics", lambda *_a: gate.Check("cognitive", "pass"))
    limits: list[object] = []

    def run_command(*_args: object, **kwargs: object) -> tuple[int, str]:
        limits.append(kwargs["timeout_s"])
        return return_code, "boom"

    monkeypatch.setattr(gate, "run_command", run_command)
    report = gate.run_gate("test", repo=tmp_path)
    assert limits == [gate.SUITE_TIMEOUT_S]
    assert report.blocked is True
    assert "Status: **PASS**" not in report.to_markdown()
