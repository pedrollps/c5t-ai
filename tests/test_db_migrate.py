"""Test db migrate, including apply requires backup."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from c5t.verification.loop import cli, db


def _roots(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "migrations_base"
    shutil.copytree(db.migrations_dir(), base)
    full = tmp_path / "migrations_full"
    shutil.copytree(base, full)
    (full / "008_pending_probe.sql").write_text(
        "CREATE TABLE pending_probe (id INTEGER PRIMARY KEY);\n",
        encoding="utf-8",
    )
    return base, full


def _connection(tmp_path: Path, base: Path):
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection, root=base)
    return connection


def test_apply_requires_backup(tmp_path: Path) -> None:
    base, full = _roots(tmp_path)
    connection = _connection(tmp_path, base)
    try:
        with pytest.raises(db.MigrationError, match="backup"):
            db.apply_migrations(connection, [8], root=full)
        assert db.pending_migrations(connection, root=full) == [8]
    finally:
        connection.close()


def test_apply_with_backup_and_manifest(tmp_path: Path) -> None:
    base, full = _roots(tmp_path)
    connection = _connection(tmp_path, base)
    backup = tmp_path / "backup.db"
    try:
        assert db.apply_migrations(connection, [8], backup=backup, root=full) == 1
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "pending_probe" in tables
        assert db.pending_migrations(connection, root=full) == []
        assert backup.is_file()
        manifest = json.loads((tmp_path / "backup.db.json").read_text(encoding="utf-8"))
        assert manifest["backup"] == str(backup.resolve())
        assert len(manifest["sha256"]) == 64
    finally:
        connection.close()


def test_apply_list_must_match_pending(tmp_path: Path) -> None:
    base, full = _roots(tmp_path)
    connection = _connection(tmp_path, base)
    backup = tmp_path / "backup.db"
    try:
        with pytest.raises(db.MigrationError, match="apply"):
            db.apply_migrations(connection, [6], backup=backup, root=full, repo=tmp_path)
        assert db.pending_migrations(connection, root=full) == [8]
    finally:
        connection.close()


def test_backup_cannot_live_inside_repo(tmp_path: Path) -> None:
    base, full = _roots(tmp_path)
    connection = _connection(tmp_path, base)
    try:
        with pytest.raises(db.MigrationError, match="outside"):
            db.apply_migrations(
                connection,
                [8],
                backup=tmp_path / "inside.db",
                root=full,
                repo=tmp_path,
            )
    finally:
        connection.close()


def test_backup_is_never_overwritten(tmp_path: Path) -> None:
    base, full = _roots(tmp_path)
    connection = _connection(tmp_path, base)
    backup = tmp_path / "backup.db"
    backup.write_text("already here", encoding="utf-8")
    try:
        with pytest.raises(db.MigrationError, match="exists"):
            db.apply_migrations(connection, [8], backup=backup, root=full)
    finally:
        connection.close()


def test_db_status_does_not_create_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "missing.db"
    monkeypatch.setenv("C5T_DB", str(target))
    assert cli.main(["db", "status", "--json"]) == 0
    assert not target.exists()


def test_db_migrate_rejects_invalid_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "missing.db"
    monkeypatch.setenv("C5T_DB", str(target))
    assert cli.main(["db", "migrate", "--apply", "abc"]) == 2
    assert not target.exists()
