"""The c5t-data-check command."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from c5t.verification.packs.data.cli import main
from c5t.verification.packs.data.tests.conftest import FIXTURE


def test_prints_one_json_object(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data.residual", "--input", str(FIXTURE / "input.json")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"value", "unit", "status", "evidence", "reason"}
    assert out["status"] == "PASS"


def test_fail_still_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["data.hash", "--input", str(FIXTURE / "mutants" / "tampered.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_stdin_uses_the_current_folder(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(FIXTURE)
    monkeypatch.setattr("sys.stdin", io.StringIO((FIXTURE / "input.json").read_text("utf-8")))
    assert main(["data.schema", "--input", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


@pytest.mark.parametrize(
    "args",
    [
        ["data.nope", "--input", "x.json"],
        ["data.hash", "--input", "does-not-exist.json"],
    ],
)
def test_usage_errors_exit_2(
    args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(args) == 2


def test_non_object_json_exits_2(tmp_path: Path) -> None:
    path = tmp_path / "in.json"
    path.write_text("[1, 2]")
    assert main(["data.hash", "--input", str(path)]) == 2
