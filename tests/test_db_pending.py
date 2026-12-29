"""Test db pending, including pending migrations is read only."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from c5t.verification.loop import db, intent_cli, paths


def _migrations_with_extra(tmp_path: Path) -> Path:
    root = tmp_path / "migrations"
    shutil.copytree(db.migrations_dir(), root)
    (root / "008_pending_probe.sql").write_text(
        "CREATE TABLE pending_probe (id INTEGER PRIMARY KEY);\n",
        encoding="utf-8",
    )
    return root


def test_pending_migrations_is_read_only(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(connection)
        root = _migrations_with_extra(tmp_path)
        assert db.pending_migrations(connection, root=root) == [8]
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "pending_probe" not in tables
    finally:
        connection.close()


def test_require_current_schema_rejects_pending(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(connection)
        root = _migrations_with_extra(tmp_path)
        with pytest.raises(db.PendingMigrationsError):
            db.require_current_schema(connection, root=root)
    finally:
        connection.close()


def test_intent_connect_does_not_auto_migrate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "fresh.db"
    monkeypatch.setenv("C5T_DB", str(target))
    with pytest.raises(db.PendingMigrationsError), intent_cli._connect():
        pass
    assert paths.db_path() == target
    connection = db.connect(target)
    try:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        connection.close()
    assert "schema_migrations" not in tables
