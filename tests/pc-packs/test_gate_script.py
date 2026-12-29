"""Tests for the advisory reports in tools/pc-packs/gate.py.

Run explicitly (the gate's own pytest step only collects ``packs``):
    pytest tests/test_gate_script.py
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

GATE_PATH = Path(__file__).resolve().parents[2] / "tools" / "pc-packs" / "gate.py"
_spec = importlib.util.spec_from_file_location("gate", GATE_PATH)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _no_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "_resolve", lambda program: None)
    monkeypatch.setattr(gate.importlib.util, "find_spec", lambda name: None)


def test_pip_audit_missing_is_indeterminate(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_tool(monkeypatch)
    assert gate.pip_audit_report() == ("INDETERMINATE", "tool_missing")


def test_pip_audit_unparseable_output_is_indeterminate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "_resolve", lambda program: "pip-audit")
    offline = subprocess.CompletedProcess([], 1, stdout="", stderr="ConnectionError")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: offline)
    status, detail = gate.pip_audit_report()
    assert status == "INDETERMINATE"
    assert "audit_failed" in detail


def test_pip_audit_reports_vulnerabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "_resolve", lambda program: "pip-audit")
    out = '{"dependencies": [{"name": "x", "version": "1", "vulns": [{"id": "PYSEC-1"}]}]}'
    found = subprocess.CompletedProcess([], 1, stdout=out, stderr="")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: found)
    assert gate.pip_audit_report() == ("REPORT", "1 known vulnerabilities")


def test_file_length_flags_801_line_file(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    (tmp_path / "big.py").write_text("x = 1\n" * 801)
    (tmp_path / "medium.py").write_text("x = 1\n" * 501)
    (tmp_path / "small.py").write_text("x = 1\n" * 500)
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_big.py").write_text("x = 1\n" * 801)  # tests warn only above 800
    hidden = tmp_path / ".venv"
    hidden.mkdir()
    (hidden / "huge.py").write_text("x = 1\n" * 5000)

    status, detail = gate.file_length_report(tmp_path)

    out = capsys.readouterr().out
    assert status == "REPORT"
    assert detail == "1 over block ceiling, 2 over warn ceiling"
    assert "BLOCK   801  big.py" in out
    assert "WARN    501  medium.py" in out
    assert "WARN    801  tests/test_big.py" in out
    assert "small.py" not in out
    assert "huge.py" not in out


@pytest.mark.parametrize("blocking_ok", [True, False])
def test_advisory_does_not_change_exit_code(
    monkeypatch: pytest.MonkeyPatch, blocking_ok: bool
) -> None:
    monkeypatch.setattr(
        gate, "run_step", lambda name, args: (blocking_ok, "" if blocking_ok else "x")
    )

    def boom() -> tuple[str, str]:
        raise RuntimeError("advisory crashed")

    monkeypatch.setattr(
        gate,
        "ADVISORY",
        (("ok", lambda: ("REPORT", "99 violations")), ("boom", boom), ("missing", _missing)),
    )
    assert gate.main() == (0 if blocking_ok else 1)


def _missing() -> tuple[str, str]:
    return "INDETERMINATE", "tool_missing"


def test_advisory_crash_becomes_indeterminate(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> tuple[str, str]:
        raise RuntimeError("advisory crashed")

    monkeypatch.setattr(gate, "ADVISORY", (("boom", boom),))
    [(name, status, detail)] = gate.run_advisory()
    assert (name, status) == ("boom", "INDETERMINATE")
    assert "advisory crashed" in detail


def test_strict_lint_missing_ruff_is_indeterminate(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_tool(monkeypatch)
    assert gate.strict_lint_report() == ("INDETERMINATE", "tool_missing")


def test_strict_lint_lists_violations(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    item = {"filename": str(gate.REPO_ROOT / "a.py"), "location": {"row": 3}}
    out = json.dumps([{**item, "code": "C901", "message": "too complex"}])
    monkeypatch.setattr(
        gate.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, out, "")
    )
    assert gate.strict_lint_report() == ("REPORT", "1 violations")
    assert "a.py:3: C901 too complex" in capsys.readouterr().out
