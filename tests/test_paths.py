"""Test paths, including data dir override."""

from __future__ import annotations

from pathlib import Path

import pytest

from c5t.verification.loop import paths


def test_data_dir_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "state"
    monkeypatch.setenv("C5T_DATA_DIR", str(target))
    assert paths.data_dir() == target.resolve()


def test_data_dir_localappdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("C5T_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_dir() == (tmp_path / "c5t").resolve()


def test_data_dir_home_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("C5T_DATA_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert paths.data_dir() == (Path.home() / ".local" / "share" / "c5t").resolve()


def test_db_path_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("C5T_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("C5T_DB", raising=False)
    assert paths.db_path() == (tmp_path / "c5t.db").resolve()
