"""The four fixed flows run end to end on the practice data, through the real pack commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.flows import runner
from c5t.flows.cli import main


def _statuses(out: dict) -> dict[str, str]:
    return {s["step"]: s["status"] for s in out["steps"]}


def test_physics_to_decision(
    staging_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "run"
    out = runner.start("physics-to-decision", run, staging_path, {}, {})
    got = _statuses(out)
    assert out["state"] == "waiting" and out["at"] == "pick"
    assert (
        got["units"] == "INDETERMINATE" and got["equations"] == "PASS" and got["options"] == "PASS"
    )
    assert json.loads((run / "receipt-index.json").read_text("utf-8")) == {
        "rcpt-zeta-o1": "FAIL",
        "rcpt-zeta-o2": "PASS",
        "rcpt-zeta-o3": "PASS",
    }
    out = runner.answer(run, "pick", "O2", "Owner", "practice")
    assert (out["state"], out["at"]) == ("stopped", "decide")
    assert "C5T_DECISION_KEY" in out["steps"][-1]["reason"]
    monkeypatch.setenv("C5T_DECISION_KEY", "practice-key")
    out = runner.advance(run)
    assert out["state"] == "finished" and (run / "memory-items.json").is_file()
    assert list((run / "meeting" / "adr").glob("*.md"))


def test_code_fix(staging_path: Path, tmp_path: Path) -> None:
    out = runner.start("code-fix", tmp_path / "run", staging_path, {}, {})
    assert out["state"] == "finished" and _statuses(out)["check"] == "PASS"
    out = runner.start(
        "code-fix", tmp_path / "run2", staging_path, {"criteria_lock": "sha256:00"}, {}
    )
    assert (out["state"], _statuses(out)["check"]) == ("stopped", "FAIL")
    assert "criteria changed" in out["steps"][-1]["reason"]


def test_technical_writing(staging_path: Path, tmp_path: Path) -> None:
    out = runner.start("technical-writing", tmp_path / "run", staging_path, {}, {})
    assert out["state"] == "finished"
    assert (tmp_path / "run" / "anexo-a.tex").read_text("utf-8").startswith("% Anexo A")


def test_ecvt_reengage(staging_path: Path, tmp_path: Path) -> None:
    out = runner.start("ecvt-reengage", tmp_path / "run", staging_path, {}, {})
    assert out["state"] == "finished" and _statuses(out)["reengage"] == "FAIL"
    assert _statuses(out)["recording"] in ("OK", "SKIPPED")


def test_command_line(
    staging_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["list"]) == 0 and "code-fix" in capsys.readouterr().out
    assert main(["show", "code-fix"]) == 0 and '"execution"' in capsys.readouterr().out
    run = str(tmp_path / "run")
    assert (
        main(
            ["start", "code-fix", "--run", run, "--root", str(staging_path), "--param", "bug=BUG-2"]
        )
        == 0
    )
    assert '"finished"' in capsys.readouterr().out
    assert main(["status", run]) == 0 and main(["resume", run]) == 0
    capsys.readouterr()
    assert main(["start", "code-fix", "--run", run]) == 2
    assert main(["start", "code-fix", "--run", str(tmp_path / "x"), "--param", "oops"]) == 2
    assert main(["answer", run, "check", "A", "--by", "Owner"]) == 2


def test_exit_code_says_how_the_run_ended(tmp_path, capsys) -> None:
    assert (
        main(["start", "ecvt-reengage", "--run", str(tmp_path / "r"), "--root", str(tmp_path)]) == 3
    )
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ERROR" and "pass it" in out["steps"][0]["reason"]
