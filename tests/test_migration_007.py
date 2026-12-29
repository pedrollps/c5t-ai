"""Test migration 007, including 007 preserves rows events and allows canceled."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from c5t.verification.loop import db, intent


def _migrations_through_006(tmp_path: Path) -> Path:
    root = tmp_path / "migrations_006"
    root.mkdir()
    for path in sorted(db.migrations_dir().glob("*.sql")):
        if int(path.name.split("_", 1)[0]) <= 6:
            shutil.copy2(path, root / path.name)
    return root


def _migrations_full(tmp_path: Path) -> Path:
    root = tmp_path / "migrations_full"
    shutil.copytree(db.migrations_dir(), root)
    return root


def _seed(conn: sqlite3.Connection) -> str:
    intent_id = "CI-seed"
    conn.execute(
        "INSERT INTO change_intents (intent_id, created_at, kind, title, scope_json)"
        " VALUES (?, '2026-11-28T00:00:00+00:00', 'chore', 'seed', '[\"calc.py\"]')",
        (intent_id,),
    )
    conn.execute(
        "INSERT INTO change_intent_events(intent_id, ts, action, detail)"
        " VALUES (?, '2026-11-28T00:00:00+00:00', 'seed', 'seed')",
        (intent_id,),
    )
    return intent_id


def _schema(conn: sqlite3.Connection) -> dict[tuple[str, str], tuple[str, str | None]]:
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    return {
        (str(row[0]), str(row[1])): (str(row[2]), row[3])
        for row in rows
        if not str(row[1]).startswith("sqlite_autoindex")
    }


def test_007_preserves_rows_events_and_allows_canceled(tmp_path: Path) -> None:
    pre = _migrations_through_006(tmp_path)
    full = _migrations_full(tmp_path)
    conn = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(conn, root=pre)
        created = _seed(conn)
        events_before = conn.execute(
            "SELECT COUNT(*) FROM change_intent_events WHERE intent_id = ?",
            (created,),
        ).fetchone()[0]
        schema_before = _schema(conn)
        db.migrate(conn, root=full)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(change_intents)")}
        assert "branch" in columns
        assert intent.get_intent(conn, created).status == "open"
        assert (
            conn.execute(
                "SELECT branch FROM change_intents WHERE intent_id = ?", (created,)
            ).fetchone()[0]
            == ""
        )
        events_after = conn.execute(
            "SELECT COUNT(*) FROM change_intent_events WHERE intent_id = ?",
            (created,),
        ).fetchone()[0]
        assert events_after == events_before
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        conn.execute(
            "INSERT INTO change_intents"
            " (intent_id, created_at, kind, title, scope_json, branch)"
            " VALUES ('CI-branch', '2026-11-28T00:00:00+00:00', 'chore', 'branch', '[\"calc.py\"]',"
            " 'feat/test-branch')"
        )
        assert (
            conn.execute(
                "SELECT branch FROM change_intents WHERE intent_id = 'CI-branch'"
            ).fetchone()[0]
            == "feat/test-branch"
        )
        conn.execute(
            "UPDATE change_intents SET status = 'canceled' WHERE intent_id = ?",
            (created,),
        )
        assert intent.get_intent(conn, created).status == "canceled"
        schema_after = _schema(conn)
        assert (
            schema_before[("table", "change_intents")][1]
            != schema_after[("table", "change_intents")][1]
        )
        schema_before.pop(("table", "change_intents"))
        schema_after.pop(("table", "change_intents"))
        assert ("index", "idx_change_intents_branch") in schema_after
        schema_after.pop(("index", "idx_change_intents_branch"))
        assert schema_before == schema_after
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE change_intents SET status = 'bogus' WHERE intent_id = ?",
                (created,),
            )
    finally:
        conn.close()
