"""CLI handlers for explicit database migration."""

from __future__ import annotations

import argparse
import json
import sqlite3

from . import db, paths


def _versions(raw: list[str]) -> list[int]:
    values: list[int] = []
    for item in raw:
        for part in item.split(","):
            part = part.strip()
            if part:
                try:
                    values.append(int(part))
                except ValueError as exc:
                    raise db.MigrationError(f"invalid migration version: {part}") from exc
    return values


def _status(_args: argparse.Namespace) -> int:
    target = paths.db_path()
    if target.exists():
        connection = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True)
        try:
            pending = db.pending_migrations(connection)
            applied = db.applied_versions(connection)
        finally:
            connection.close()
    else:
        pending = db.migration_versions()
        applied = []
    payload = {
        "path": str(target),
        "exists": target.exists(),
        "applied": applied,
        "pending": pending,
    }
    if _args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"db: {target}")
        print(f"applied: {applied}")
        print(f"pending: {pending}")
    return 0


def _migrate(args: argparse.Namespace) -> int:
    requested = _versions(args.apply)
    connection = db.connect()
    try:
        count = db.apply_migrations(
            connection,
            requested,
            backup=args.backup,
            repo=args.repo,
        )
    finally:
        connection.close()
    if args.json:
        print(json.dumps({"applied": requested, "count": count}, indent=2))
    else:
        print(f"applied: {count} migration(s): {requested}")
    return 0


def run(args: argparse.Namespace) -> int:
    handler = {"status": _status, "migrate": _migrate}.get(args.db_command)
    if handler is None:
        print("c5t db: missing subcommand")
        return 2
    try:
        return handler(args)
    except db.MigrationError as exc:
        print(f"c5t db: {exc}")
        return 2
