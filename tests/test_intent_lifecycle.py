"""Test intent lifecycle, including note preserves state and returns event."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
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


def _chore(scope: str = "calc.py") -> intent.IntentSpec:
    return intent.IntentSpec("chore", "Chore", (scope,))


def _failing_feature() -> intent.IntentSpec:
    command = f'"{sys.executable}" -c "raise SystemExit(1)"'
    return intent.IntentSpec("feature", "Feature", ("calc.py",), tests=(command,))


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


def test_note_preserves_state_and_returns_event(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, _chore())
    before = intent.get_intent(conn, created.intent_id)
    note = intent.note_intent(conn, created.intent_id, text="  hello  ")
    after = intent.get_intent(conn, created.intent_id)
    assert note.text == "hello"
    assert note.intent_id == created.intent_id
    assert note.event_id > 0
    assert after.status == before.status
    assert after.verified_at == before.verified_at
    assert after.base_sha == before.base_sha
    assert after.scope_sha == before.scope_sha
    assert after.detail == before.detail
    assert _event(conn, created.intent_id, "note") == {"text": "hello"}


def test_note_accepts_any_status_and_validates_text(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, _chore())
    intent.cancel_intent(conn, created.intent_id, reason="not needed")
    note = intent.note_intent(conn, created.intent_id, text="x" * 2000)
    assert note.text == "x" * 2000
    assert intent.get_intent(conn, created.intent_id).status == "canceled"
    with pytest.raises(intent.IntentValidationError):
        intent.note_intent(conn, created.intent_id, text="")
    with pytest.raises(intent.IntentValidationError):
        intent.note_intent(conn, created.intent_id, text="   ")
    with pytest.raises(intent.IntentValidationError):
        intent.note_intent(conn, created.intent_id, text="x" * 2001)
    with pytest.raises(intent.IntentNotFound):
        intent.note_intent(conn, "CI-missing", text="note")


def test_cancel_open_is_terminal_and_preserves_old_proof(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, _chore())
    cancelled = intent.cancel_intent(conn, created.intent_id, reason="  no longer needed  ")
    assert cancelled.status == "canceled"
    assert cancelled.verified_at is None
    assert cancelled.base_sha == ""
    assert cancelled.scope_sha == ""
    assert cancelled.detail == "no longer needed"
    payload = _event(conn, created.intent_id, "canceled")
    assert payload["reason"] == "no longer needed"
    assert payload["from_status"] == "open"
    assert payload["old_proof"]["status"] == "open"
    assert intent.find_active_intent(conn) is None
    with pytest.raises(intent.IntentNotFound):
        intent.check_path(conn, "calc.py", repo=Path.cwd())
    with pytest.raises(intent.IntentVerificationError):
        intent.reopen_intent(conn, created.intent_id)
    with pytest.raises(intent.IntentVerificationError):
        intent.verify_intent(conn, created.intent_id, repo=Path.cwd())
    replacement = intent.new_intent(conn, _chore())
    assert replacement.status == "open"


def test_cancel_verified_keeps_verified_at_in_old_proof(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    verified = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert verified.status == "verified"
    stored = intent.get_intent(conn, created.intent_id)
    cancelled = intent.cancel_intent(conn, created.intent_id, reason="superseded by plan")
    assert cancelled.status == "canceled"
    assert cancelled.verified_at is None
    payload = _event(conn, created.intent_id, "canceled")
    assert payload["from_status"] == "verified"
    assert payload["old_proof"]["verified_at"] == stored.verified_at
    assert payload["old_proof"]["base_sha"] == stored.base_sha


def test_cancel_failed_is_allowed(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _failing_feature())
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    cancelled = intent.cancel_intent(conn, created.intent_id, reason="test rejected")
    assert cancelled.status == "canceled"
    assert _event(conn, created.intent_id, "canceled")["from_status"] == "failed"


def test_cancel_rejects_canceled_and_superseded(conn: sqlite3.Connection) -> None:
    first = intent.new_intent(conn, _chore())
    intent.cancel_intent(conn, first.intent_id, reason="first")
    with pytest.raises(intent.IntentVerificationError):
        intent.cancel_intent(conn, first.intent_id, reason="again")
    second = intent.new_intent(conn, _chore())
    third = intent.new_intent(conn, _chore(), replace=True)
    assert third.status == "open"
    with pytest.raises(intent.IntentVerificationError):
        intent.cancel_intent(conn, second.intent_id, reason="superseded")
    with pytest.raises(intent.IntentValidationError):
        intent.cancel_intent(conn, third.intent_id, reason="   ")
    with pytest.raises(intent.IntentValidationError):
        intent.cancel_intent(conn, third.intent_id, reason="x" * 2001)
    with pytest.raises(intent.IntentNotFound):
        intent.cancel_intent(conn, "CI-missing", reason="missing")


def test_cancel_most_recent_exposes_older_verified_and_blocks_staged(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    older = intent.new_intent(conn, _chore())
    assert intent.verify_intent(conn, older.intent_id, repo=repo, base="HEAD").status == "verified"
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "older verified")
    newer = intent.new_intent(conn, _chore())
    assert intent.verify_intent(conn, newer.intent_id, repo=repo, base="HEAD").status == "verified"
    intent.cancel_intent(conn, newer.intent_id, reason="remove newer")
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is False
    assert "HEAD moved" in result.reason


def test_cli_note_and_cancel(conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    created = intent.new_intent(conn, _chore())
    with _env("C5T_DB", str(conn.execute("PRAGMA database_list").fetchone()[2])):
        assert (
            cli.main(["intent", "note", "--id", created.intent_id, "--text", "  cli  ", "--json"])
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["text"] == "cli"
        assert cli.main(["intent", "note", "--id", created.intent_id, "--text", "human"]) == 0
        assert "note:" in capsys.readouterr().out
        assert (
            cli.main(["intent", "cancel", "--id", created.intent_id, "--reason", "done", "--json"])
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "canceled"
        assert cli.main(["intent", "note", "--id", created.intent_id, "--text", ""]) == 2
        assert "c5t intent:" in capsys.readouterr().err
