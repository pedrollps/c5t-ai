"""Tests for cli.py: both commands, exit codes, output."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from c5t.verification.packs.writing.cli import check_main, main
from c5t.verification.packs.writing.tests.conftest import FIXTURE, needs_pdflatex


def test_check_prints_one_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_main(["writing.markers", "--input", str(FIXTURE / "input.json")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS" and set(out) == {"value", "unit", "status", "evidence", "reason"}


def test_check_exit_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check_main(["style.nope", "--input", "x"]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert check_main(["writing.markers", "--input", str(bad)]) == 2
    bad.write_text("[]", encoding="utf-8")
    assert check_main(["writing.markers", "--input", str(bad)]) == 2
    assert "unknown check" in capsys.readouterr().err


def test_check_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(FIXTURE)
    monkeypatch.setattr("sys.stdin", io.StringIO((FIXTURE / "input.json").read_text("utf-8")))
    assert check_main(["writing.numbers", "--input", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


def test_annex_and_render(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "anexo.csv"
    assert (
        main(
            [
                "annex",
                "--claims",
                str(FIXTURE / "claims.toml"),
                "--receipts",
                str(FIXTURE / "receipts"),
                "--format",
                "csv",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert out.read_text("utf-8").startswith("ID,Afirmação")
    assert (
        main(
            [
                "annex",
                "--claims",
                str(FIXTURE / "claims.toml"),
                "--receipts",
                str(FIXTURE / "receipts"),
            ]
        )
        == 0
    )
    assert "\\caption*{Anexo A}" in capsys.readouterr().out
    assert main(["render", "--report", str(FIXTURE / "report.toml")]) == 0
    assert capsys.readouterr().out == (FIXTURE / "reference" / "standin.tex").read_text("utf-8")


def test_main_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["render", "--report", str(tmp_path / "none.toml")]) == 1
    assert "BadInputError" in capsys.readouterr().err
    failing = FIXTURE / "mutants" / "failed-receipt.toml"
    assert main(["build", "--report", str(failing), "--outdir", str(tmp_path)]) == 1


@needs_pdflatex
def test_build_writes_pdf(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", "--report", str(FIXTURE / "report.toml"), "--outdir", str(tmp_path)]) == 0
    assert Path(capsys.readouterr().out.strip()).read_bytes().startswith(b"%PDF")
