"""SQLite access for c5t-harness.

One writer is the rule: the API process owns writes; CLI and MCP use the local
API. Direct connections here are for bootstrap, tests and explicit offline use.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import paths

BUSY_TIMEOUT_MS = 5000
REBUILD_MIGRATIONS = frozenset({7})


class MigrationError(RuntimeError):
    """A migration changed after it was applied, or could not be applied atomically."""


class PendingMigrationsError(MigrationError):
    """The database is behind the migration files; explicit migration is required."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def migrations_dir() -> Path:
    return paths.repo_root() / "migrations"


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a connection with the operational PRAGMAs applied."""
    target = Path(db_path) if db_path else paths.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def _identity(value: object) -> str:
    return "" if value is None else str(value)


def _ensure_identity_columns(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL,"
        " name TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '')"
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(schema_migrations)")}
    if "name" not in columns:
        conn.execute("ALTER TABLE schema_migrations ADD COLUMN name TEXT NOT NULL DEFAULT ''")
    if "sha256" not in columns:
        conn.execute("ALTER TABLE schema_migrations ADD COLUMN sha256 TEXT NOT NULL DEFAULT ''")


def _statements(sql: str) -> Iterator[str]:
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                yield statement
            buffer = ""
    if buffer.strip():
        yield buffer.strip()


def _apply_migration(
    conn: sqlite3.Connection, version: int, name: str, digest: str, sql: str
) -> None:
    rebuild = version in REBUILD_MIGRATIONS
    previous_fk = int(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    if rebuild:
        conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with transaction(conn):
            for statement in _statements(sql):
                conn.execute(statement)
            if rebuild:
                violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise MigrationError(f"foreign key violations after migration {version}")
            conn.execute(
                "INSERT INTO schema_migrations(version, applied_at, name, sha256)"
                " VALUES (?, ?, ?, ?)",
                (version, utc_now(), name, digest),
            )
    finally:
        if rebuild:
            conn.execute(f"PRAGMA foreign_keys={previous_fk}")


def _migration_files(root: Path | None) -> list[Path]:
    directory = root if root is not None else migrations_dir()
    return sorted(directory.glob("*.sql"))


def _applied_identity(conn: sqlite3.Connection) -> dict[int, tuple[str, str]]:
    return {
        int(row[0]): (_identity(row[1]), _identity(row[2]))
        for row in conn.execute("SELECT version, name, sha256 FROM schema_migrations")
    }


def _has_schema_migrations(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    return row is not None


def _read_applied_identity(conn: sqlite3.Connection) -> dict[int, tuple[str, str]]:
    if not _has_schema_migrations(conn):
        return {}
    columns = {row[1] for row in conn.execute("PRAGMA table_info(schema_migrations)")}
    if "name" not in columns or "sha256" not in columns:
        raise MigrationError("schema_migrations identity columns are missing; run c5t db migrate")
    return _applied_identity(conn)


def _check_identity_readonly(applied: dict[int, tuple[str, str]], files: list[Path]) -> None:
    by_version = {
        int(path.name.split("_", 1)[0]): (
            path.name,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in files
    }
    for version, old in applied.items():
        if version not in by_version:
            raise MigrationError(f"migrations applied without file: [{version}]")
        current_name, current_digest = by_version[version]
        old_name, old_digest = old
        if old_name == "" or old_digest == "":
            raise MigrationError(f"migration {version} identity incomplete; run c5t db migrate")
        if old_name != current_name or old_digest != current_digest:
            raise MigrationError(
                f"migration {version} changed: {old_name!r}/{old_digest} != "
                f"{current_name!r}/{current_digest}"
            )


def pending_migrations(conn: sqlite3.Connection, *, root: Path | None = None) -> list[int]:
    """Return pending migration versions without creating or mutating anything."""
    files = _migration_files(root)
    applied = _read_applied_identity(conn)
    _check_identity_readonly(applied, files)
    return [
        int(path.name.split("_", 1)[0])
        for path in files
        if int(path.name.split("_", 1)[0]) not in applied
    ]


def require_current_schema(conn: sqlite3.Connection, *, root: Path | None = None) -> None:
    """Fail closed when the database has pending migrations."""
    pending = pending_migrations(conn, root=root)
    if pending:
        joined = ", ".join(f"{version:03d}" for version in pending)
        raise PendingMigrationsError(
            f"pending migrations: {joined}; run c5t db migrate --apply {joined}"
        )


def migration_versions(root: Path | None = None) -> list[int]:
    return [int(path.name.split("_", 1)[0]) for path in _migration_files(root)]


def _connection_path(conn: sqlite3.Connection) -> Path:
    row = conn.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        raise MigrationError("cannot determine database path")
    return Path(row[2]).resolve()


def _table_counts(conn: sqlite3.Connection, tables: tuple[str, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in tables:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        if exists is not None:
            counts[table] = int(
                conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608
            )
    return counts


def _schema_rows(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    return [
        (str(row[0]), str(row[1]), str(row[2]))
        for row in conn.execute(
            "SELECT version, name, sha256 FROM schema_migrations ORDER BY version"
        )
    ]


def applied_versions(conn: sqlite3.Connection) -> list[int]:
    return sorted(_read_applied_identity(conn))


def backup_database(conn: sqlite3.Connection, target: Path) -> dict[str, object]:
    """Create and verify a consistent SQLite backup before migration."""
    target = target.resolve()
    if target.exists():
        raise MigrationError(f"backup already exists: {target}")
    source = _connection_path(conn)
    if target == source:
        raise MigrationError("backup cannot be the live database")
    target.parent.mkdir(parents=True, exist_ok=True)
    destination = sqlite3.connect(str(target))
    try:
        conn.backup(destination)
    finally:
        destination.close()
    verification = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True)
    try:
        integrity = verification.execute("PRAGMA integrity_check").fetchall()
        if integrity != [("ok",)]:
            raise MigrationError(f"backup integrity check failed: {integrity}")
        if _schema_rows(verification) != _schema_rows(conn):
            raise MigrationError("backup schema_migrations differ from live database")
        tables = ("change_intents", "change_intent_events", "decisions")
        if _table_counts(verification, tables) != _table_counts(conn, tables):
            raise MigrationError("backup row counts differ from live database")
    finally:
        verification.close()
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest_path = target.with_name(f"{target.name}.json")
    if manifest_path.exists():
        raise MigrationError(f"backup manifest already exists: {manifest_path}")
    manifest: dict[str, object] = {
        "backup": str(target),
        "sha256": digest,
        "source": str(source),
        "version": max(applied_versions(conn), default=0),
        "counts": _table_counts(conn, ("change_intents", "change_intent_events", "decisions")),
        "created_at": utc_now(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


def _backup_before_apply(conn: sqlite3.Connection, backup: Path | None, repo: Path | None) -> None:
    live_path = _connection_path(conn)
    if live_path.exists() and live_path.stat().st_size > 0 and backup is None:
        raise MigrationError("--backup is required for a non-empty database")
    if backup is not None:
        backup = backup.resolve()
        repository = (repo or paths.repo_root()).resolve()
        if backup.is_relative_to(repository):
            raise MigrationError("backup must be outside the repository")
        backup_database(conn, backup)


def apply_migrations(
    conn: sqlite3.Connection,
    versions: Sequence[int],
    *,
    backup: Path | None = None,
    root: Path | None = None,
    repo: Path | None = None,
) -> int:
    """Apply exactly the explicitly selected pending migrations."""
    files = _migration_files(root)
    pending = pending_migrations(conn, root=root)
    requested = list(versions)
    if requested != pending:
        raise MigrationError(
            f"apply list does not match pending migrations: requested={requested} pending={pending}"
        )
    if not pending:
        return 0
    if not _has_schema_migrations(conn):
        _ensure_identity_columns(conn)
    _backup_before_apply(conn, backup, repo)
    count = 0
    by_version = {int(path.name.split("_", 1)[0]): path for path in files}
    for version in pending:
        path = by_version[version]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        _apply_migration(conn, version, path.name, digest, path.read_text(encoding="utf-8"))
        count += 1
    return count


def _check_orphans(applied: dict[int, tuple[str, str]], files: list[Path]) -> None:
    versions = {int(path.name.split("_", 1)[0]) for path in files}
    orphans = sorted(set(applied) - versions)
    if orphans:
        raise MigrationError(f"migrations applied without file: {orphans}")


def _reconcile_existing(
    conn: sqlite3.Connection,
    version: int,
    current: tuple[str, str],
    old: tuple[str, str],
) -> None:
    name, digest = current
    old_name, old_digest = old
    if old_name == "" and old_digest == "":
        conn.execute(
            "UPDATE schema_migrations SET name = ?, sha256 = ? WHERE version = ?",
            (name, digest, version),
        )
        return
    if old_name == "" and old_digest == digest:
        conn.execute(
            "UPDATE schema_migrations SET name = ? WHERE version = ?",
            (name, version),
        )
        return
    if old_digest == "" and old_name == name:
        conn.execute(
            "UPDATE schema_migrations SET sha256 = ? WHERE version = ?",
            (digest, version),
        )
        return
    if old_name != name or old_digest != digest:
        raise MigrationError(
            f"migration {version} changed: {old_name!r}/{old_digest} != {name!r}/{digest}"
        )


def migrate(conn: sqlite3.Connection, *, root: Path | None = None) -> int:
    """Apply pending migrations atomically and verify the identity of applied ones."""
    _ensure_identity_columns(conn)
    files = _migration_files(root)
    applied = _applied_identity(conn)
    _check_orphans(applied, files)
    count = 0
    for path in files:
        version = int(path.name.split("_", 1)[0])
        current = (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
        if version in applied:
            _reconcile_existing(conn, version, current, applied[version])
            continue
        _apply_migration(conn, version, *current, path.read_text(encoding="utf-8"))
        count += 1
    return count


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    """Explicit transaction; nested transactions are not supported."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
