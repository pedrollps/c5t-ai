"""Test migration guard, including rebuild migrations are registered."""

from __future__ import annotations

from c5t.verification.loop import db


def test_rebuild_migrations_are_registered() -> None:
    for path in sorted(db.migrations_dir().glob("*.sql")):
        text = path.read_text(encoding="utf-8").upper()
        if "DROP TABLE" not in text and "RENAME TO" not in text:
            continue
        version = int(path.name.split("_", 1)[0])
        assert version in db.REBUILD_MIGRATIONS, (
            f"migration {path.name} rebuilds a table; add {version} to REBUILD_MIGRATIONS"
        )
