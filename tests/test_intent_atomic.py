"""Test intent atomic, including replace records reason and events."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import cli, db, intent


@pytest.fixture
def conn(migrated_db: Path) -> Generator[sqlite3.Connection, None, None]:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str) -> None:
    run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@copy_cached
def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "base")
    return repo


def _chore() -> intent.IntentSpec:
    return intent.IntentSpec("chore", "Chore", ("calc.py",))


def _event(conn: sqlite3.Connection, intent_id: str, action: str) -> dict[str, object]:
    row = conn.execute(
        "SELECT detail FROM change_intent_events WHERE intent_id = ? AND action = ?"
        " ORDER BY event_id DESC LIMIT 1",
        (intent_id, action),
    ).fetchone()
    assert row is not None
    return json.loads(str(row[0]))


@contextmanager
def _env(name: str, value: str) -> Generator[None, None, None]:
    old = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = old


def test_replace_records_reason_and_events(conn: sqlite3.Connection) -> None:
    first = intent.new_intent(conn, _chore())
    second = intent.new_intent(conn, _chore(), replace=True, replace_reason="new evidence")
    assert intent.get_intent(conn, first.intent_id).status == "superseded"
    superseded = _event(conn, first.intent_id, "superseded")
    assert superseded == {"reason": "new evidence", "replaced_by": second.intent_id}
    supersedes = _event(conn, second.intent_id, "supersedes")
    assert supersedes == {"replaced": first.intent_id}


def test_replace_reason_validation_and_no_replace(conn: sqlite3.Connection) -> None:
    first = intent.new_intent(conn, _chore())
    with pytest.raises(intent.IntentValidationError):
        intent.new_intent(conn, _chore(), replace=True, replace_reason="")
    with pytest.raises(intent.IntentValidationError):
        intent.new_intent(conn, _chore(), replace=True, replace_reason="x" * 2001)
    with pytest.raises(intent.IntentValidationError):
        intent.new_intent(conn, _chore(), replace=False, replace_reason="ignored")
    assert intent.get_intent(conn, first.intent_id).status == "open"


def test_new_intent_conflict_is_still_rejected(conn: sqlite3.Connection) -> None:
    first = intent.new_intent(conn, _chore())
    with pytest.raises(intent.IntentConflict):
        intent.new_intent(conn, _chore())
    assert intent.get_intent(conn, first.intent_id).status == "open"


def test_replace_requires_reason_in_cli(
    conn: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)
    first = intent.new_intent(conn, _chore(), repo=repo)
    with _env("C5T_DB", str(conn.execute("PRAGMA database_list").fetchone()[2])):
        assert (
            cli.main(
                [
                    "intent",
                    "new",
                    "--kind",
                    "chore",
                    "--title",
                    "replacement",
                    "--scope",
                    "calc.py",
                    "--repo",
                    str(repo),
                    "--replace",
                ]
            )
            == 2
        )
        assert "replace-reason" in capsys.readouterr().err
        assert (
            cli.main(
                [
                    "intent",
                    "new",
                    "--kind",
                    "chore",
                    "--title",
                    "replacement",
                    "--scope",
                    "calc.py",
                    "--repo",
                    str(repo),
                    "--replace",
                    "--replace-reason",
                    "cli reason",
                    "--json",
                ]
            )
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "open"
    assert intent.get_intent(conn, first.intent_id).status == "superseded"


def test_reopen_with_two_connections_is_serialized(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    other = db.connect(tmp_path / "c5t.db")
    try:
        intent.reopen_intent(conn, created.intent_id, reason="first connection")
        with pytest.raises(intent.IntentVerificationError):
            intent.reopen_intent(other, created.intent_id, reason="second connection")
        assert intent.get_intent(other, created.intent_id).status == "open"
    finally:
        other.close()
