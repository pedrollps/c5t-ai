"""Test db, including wal and pragmas."""

from __future__ import annotations

import hashlib
import inspect
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from c5t.verification.loop import db


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    yield connection
    connection.close()


def add_run(conn: sqlite3.Connection, run_id: str = "r1") -> None:
    conn.execute(
        "INSERT INTO runs(run_id, ts_start, project, mode, harness, model, status, host)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, db.utc_now(), "c5t", "code", "omp", "deepseek", "running", "test"),
    )


def test_wal_and_pragmas(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "c5t.db")
    try:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        connection.close()


def test_migrate_creates_expected_tables(conn: sqlite3.Connection) -> None:
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")
    }
    expected = {
        "schema_migrations",
        "plans",
        "runs",
        "events",
        "grants",
        "llm_calls",
        "gate_results",
        "fallbacks",
        "knowledge_fts",
    }
    assert expected <= names


def test_migrate_is_idempotent(conn: sqlite3.Connection) -> None:
    assert db.migrate(conn) == 0
    count = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    assert count == len(list(db.migrations_dir().glob("*.sql")))


def test_events_are_append_only(conn: sqlite3.Connection) -> None:
    add_run(conn)
    conn.execute(
        "INSERT INTO events(run_id, ts, kind, actor, payload_json) VALUES (?, ?, ?, ?, ?)",
        ("r1", db.utc_now(), "tool_call", "omp", "{}"),
    )
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE events SET kind = 'tampered'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM events")


def test_foreign_keys_are_enforced(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO events(run_id, ts, kind, actor) VALUES (?, ?, ?, ?)",
            ("missing-run", db.utc_now(), "tool_call", "omp"),
        )


def test_grant_nonce_is_unique(conn: sqlite3.Connection) -> None:
    add_run(conn)
    values = ("g1", db.utc_now(), "r1", "c5t", "T2", "a" * 64, "nonce-1", 300, "pending")
    conn.execute(
        "INSERT INTO grants(grant_id, ts, run_id, project, tier, action_hash, nonce, ttl_s, state)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        values,
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO grants(grant_id, ts, run_id,"
            " project, tier, action_hash, nonce, ttl_s, state)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("g2", db.utc_now(), "r1", "c5t", "T2", "b" * 64, "nonce-1", 300, "pending"),
        )


def test_data_class_check(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO runs(run_id, ts_start,"
            " project, mode, harness, model, status, host, data_class)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("bad", db.utc_now(), "c5t", "code", "omp", "deepseek", "running", "test", "BOGUS"),
        )


def test_fts5_search(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO knowledge_fts(doc_id, source_path, title, body, data_class)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            "d1",
            "PLAN/SPEC.md",
            "Torque control",
            "the torque loop uses a PI controller",
            "INTERNAL",
        ),
    )
    rows = conn.execute(
        "SELECT title FROM knowledge_fts WHERE knowledge_fts MATCH 'torque'"
    ).fetchall()
    assert [row[0] for row in rows] == ["Torque control"]


def test_transaction_rolls_back(conn: sqlite3.Connection) -> None:
    with pytest.raises(RuntimeError), db.transaction(conn):
        conn.execute(
            "INSERT INTO plans(plan_id, project, status, spec_path, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            ("P-9999", "c5t", "draft", "PLAN/P-9999.md", db.utc_now()),
        )
        raise RuntimeError("boom")
    assert conn.execute("SELECT COUNT(*) FROM plans").fetchone()[0] == 0


def test_migrate_backfills_identity_from_v5(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "v5.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        for path in sorted(db.migrations_dir().glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            if version > 5:
                continue
            connection.executescript(path.read_text(encoding="utf-8"))
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (version, db.utc_now()),
            )
        db.migrate(connection)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(schema_migrations)")}
        assert {"name", "sha256"} <= columns
        for path in sorted(db.migrations_dir().glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            row = connection.execute(
                "SELECT name, sha256 FROM schema_migrations WHERE version = ?", (version,)
            ).fetchone()
            assert tuple(row) == (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 7
    finally:
        connection.close()


def test_migrate_rejects_applied_version_without_file(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "orphan.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (99, db.utc_now()),
        )
        error_type = getattr(db, "MigrationError", RuntimeError)
        with pytest.raises(error_type, match="without file"):
            db.migrate(connection)
    finally:
        connection.close()


def test_migrate_live_like_007_is_noop(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "live-like.db")
    try:
        assert db.migrate(connection) == 7
        rows_before = list(
            connection.execute(
                "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
            )
        )
        schema_before = list(connection.execute("PRAGMA table_info(schema_migrations)"))
        assert db.migrate(connection) == 0
        assert (
            list(
                connection.execute(
                    "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
                )
            )
            == rows_before
        )
        assert list(connection.execute("PRAGMA table_info(schema_migrations)")) == schema_before
    finally:
        connection.close()


def test_migrate_rejects_altered_applied_migration(tmp_path: Path) -> None:
    assert "root" in inspect.signature(db.migrate).parameters
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    path = migrations / "001_ok.sql"
    path.write_text("CREATE TABLE one(x INTEGER);\n", encoding="utf-8")
    connection = db.connect(tmp_path / "altered.db")
    try:
        db.migrate(connection, root=migrations)
        path.write_text("CREATE TABLE one(x INTEGER, y INTEGER);\n", encoding="utf-8")
        with pytest.raises(db.MigrationError, match="changed"):
            db.migrate(connection, root=migrations)
    finally:
        connection.close()


def test_migrate_rolls_back_bad_migration(tmp_path: Path) -> None:
    assert "root" in inspect.signature(db.migrate).parameters
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_bad.sql").write_text(
        "CREATE TABLE partial(x INTEGER);\nINSERT INTO missing_table VALUES (1);\n",
        encoding="utf-8",
    )
    connection = db.connect(tmp_path / "bad.db")
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.migrate(connection, root=migrations)
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert "partial" not in names
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0
        assert not connection.in_transaction
    finally:
        connection.close()


def test_migrate_splits_trigger_and_string_semicolons(tmp_path: Path) -> None:
    assert "root" in inspect.signature(db.migrate).parameters
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_trigger.sql").write_text(
        "CREATE TABLE t(x TEXT);\n"
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "  UPDATE t SET x = x || ';ok' WHERE rowid = NEW.rowid;\n"
        "END;\n"
        "INSERT INTO t(x) VALUES ('a;b');\n",
        encoding="utf-8",
    )
    connection = db.connect(tmp_path / "trigger.db")
    try:
        assert db.migrate(connection, root=migrations) == 1
        assert connection.execute("SELECT x FROM t").fetchone()[0] == "a;b;ok"
    finally:
        connection.close()


def test_migrate_accepts_live_db_state(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "live.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL,"
            " name TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '')"
        )
        for path in sorted(db.migrations_dir().glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at, name, sha256)"
                " VALUES (?, ?, ?, ?)",
                (
                    version,
                    db.utc_now(),
                    path.name,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                ),
            )
        before = list(
            connection.execute(
                "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
            )
        )
        assert db.migrate(connection) == 0
        assert (
            list(
                connection.execute(
                    "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
                )
            )
            == before
        )
    finally:
        connection.close()


def test_migrate_backfills_empty_identity(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "empty-identity.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL,"
            " name TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '')"
        )
        for path in sorted(db.migrations_dir().glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at, name, sha256)"
                " VALUES (?, ?, '', '')",
                (version, db.utc_now()),
            )
        db.migrate(connection)
        for path in sorted(db.migrations_dir().glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            row = connection.execute(
                "SELECT name, sha256 FROM schema_migrations WHERE version = ?", (version,)
            ).fetchone()
            assert tuple(row) == (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
    finally:
        connection.close()


def test_migrate_backfills_null_and_partial_identity(tmp_path: Path) -> None:
    assert "root" in inspect.signature(db.migrate).parameters
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    files = ["001_ok.sql", "002_ok.sql", "003_ok.sql", "004_ok.sql"]
    for number, name in enumerate(files, start=1):
        (migrations / name).write_text(f"CREATE TABLE t{number}(x INTEGER);\n", encoding="utf-8")
    digests = [hashlib.sha256((migrations / name).read_bytes()).hexdigest() for name in files]
    connection = db.connect(tmp_path / "partial.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL,"
            " name TEXT, sha256 TEXT)"
        )
        connection.executemany(
            "INSERT INTO schema_migrations(version, applied_at, name, sha256) VALUES (?, ?, ?, ?)",
            [
                (1, db.utc_now(), None, None),
                (2, db.utc_now(), "", ""),
                (3, db.utc_now(), files[2], ""),
                (4, db.utc_now(), "", digests[3]),
            ],
        )
        db.migrate(connection, root=migrations)
        rows = list(
            connection.execute(
                "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
            )
        )
        assert [tuple(row) for row in rows] == [
            (index, name, digest)
            for index, (name, digest) in enumerate(zip(files, digests, strict=True), start=1)
        ]
    finally:
        connection.close()


def test_migrate_rejects_renamed_applied_migration(tmp_path: Path) -> None:
    assert "root" in inspect.signature(db.migrate).parameters
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    path = migrations / "001_ok.sql"
    path.write_text("CREATE TABLE one(x INTEGER);\n", encoding="utf-8")
    connection = db.connect(tmp_path / "renamed.db")
    try:
        db.migrate(connection, root=migrations)
        path.rename(migrations / "001_renamed.sql")
        with pytest.raises(db.MigrationError, match="changed"):
            db.migrate(connection, root=migrations)
    finally:
        connection.close()


def test_migrate_rejects_orphan_before_applying(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "orphan-identity.db")
    try:
        connection.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL,"
            " name TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '')"
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at, name, sha256) VALUES (?, ?, ?, ?)",
            (99, db.utc_now(), "999_orphan.sql", "deadbeef"),
        )
        error_type = getattr(db, "MigrationError", RuntimeError)
        with pytest.raises(error_type, match="without file"):
            db.migrate(connection)
        assert {row[0] for row in connection.execute("SELECT version FROM schema_migrations")} == {
            99
        }
    finally:
        connection.close()
