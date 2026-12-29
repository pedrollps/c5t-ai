"""Test gate partial, including run gate no tests is partial."""

from __future__ import annotations

import pytest

from c5t.verification.loop import cli, gate


@pytest.mark.xdist_group("repo_root")
def test_run_gate_no_tests_is_partial(gate_report_no_tests) -> None:
    report = gate_report_no_tests

    assert report.blocked is False
    assert report.partial is True
    assert report.to_dict()["partial"] is True
    assert "Status: **PARTIAL**" in report.to_markdown()


def test_cli_gate_partial(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = gate.GateReport("test", "now", (gate.Check("types", "pass"),), False, True)
    monkeypatch.setattr(gate, "run_gate", lambda **kwargs: report)

    assert cli.main(["gate", "--no-tests"]) == 0
    assert "gate: PARTIAL" in capsys.readouterr().out
