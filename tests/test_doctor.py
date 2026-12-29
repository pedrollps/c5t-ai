"""Test doctor, including doctor ok."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from c5t.verification.loop import cli, doctor


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()
    monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("C5T_DB", str(tmp_path / "data" / "c5t.db"))
    return root


def test_doctor_ok(repo: Path) -> None:
    report = doctor.run(repo)
    assert report.ok
    assert report.db_outside_repo
    assert report.db_dir_writable
    assert report.secret_files == ()
    assert Path(report.db).parent == Path(report.db_dir)


def test_doctor_detects_env(repo: Path) -> None:
    (repo / ".env").write_text("SECRET=1\n", encoding="utf-8")
    report = doctor.run(repo)
    assert not report.ok
    assert ".env" in report.secret_files


def test_doctor_rejects_db_inside_repo(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C5T_DB", str(repo / "c5t.db"))
    report = doctor.run(repo)
    assert not report.ok
    assert not report.db_outside_repo


def test_cli_json(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["doctor", "--json", "--repo", str(repo)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["repo"] == str(repo.resolve())
    assert payload["secret_files"] == []


def test_cli_human_fails_on_secret(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / ".env").write_text("X=1\n", encoding="utf-8")
    code = cli.main(["doctor", "--repo", str(repo)])
    assert code == 1
    out = capsys.readouterr().out
    assert "secrets: .env" in out
    assert "status: FAIL" in out
