"""Test intent failed scope, including failed verify records failed scope."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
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


def _failing_feature() -> intent.IntentSpec:
    command = f'"{sys.executable}" -c "raise SystemExit(1)"'
    return intent.IntentSpec("feature", "Feature", ("calc.py",), tests=(command,))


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


def test_failed_verify_records_failed_scope(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _failing_feature())
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    stored = intent.get_intent(conn, created.intent_id)
    assert stored.scope_sha == ""
    payload = _event(conn, created.intent_id, "failed")
    assert payload["failed_scope_sha"] == intent.scope_sha(repo, created.scope)


def test_reopen_failed_records_reason_and_blocks_same_scope(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _failing_feature())
    assert intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "failed"
    failed_scope = intent.scope_sha(repo, created.scope)
    reopened = intent.reopen_intent(conn, created.intent_id, reason="change the hypothesis")
    assert reopened.status == "open"
    payload = _event(conn, created.intent_id, "reopened")
    assert payload["reason"] == "change the hypothesis"
    assert payload["failed_scope_sha"] == failed_scope
    assert payload["old_proof"]["status"] == "failed"

    def must_not_run(*_args: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("verify ran tests with the same failed scope")

    result = intent.verify_intent(
        conn, created.intent_id, repo=repo, base="HEAD", runner=must_not_run
    )
    assert result.status == "failed"
    assert "failed scope unchanged" in result.detail


def test_reopen_failed_allows_verify_after_scope_changes(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _failing_feature())
    assert intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "failed"
    intent.reopen_intent(conn, created.intent_id, reason="new evidence")
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")

    def passes(*_args: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, "", "")

    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD", runner=passes)
    assert result.status == "verified"


def test_reopen_verified_records_reason_without_failed_scope(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    intent.reopen_intent(conn, created.intent_id, reason="recheck")
    payload = _event(conn, created.intent_id, "reopened")
    assert payload["reason"] == "recheck"
    assert "failed_scope_sha" not in payload
    assert payload["old_proof"]["status"] == "verified"


def test_reopen_rejects_explicit_empty_or_long_reason(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, _chore())
    intent.cancel_intent(conn, created.intent_id, reason="setup")
    with pytest.raises(intent.IntentValidationError):
        intent.reopen_intent(conn, created.intent_id, reason="")


def test_cli_reopen_requires_and_accepts_reason(
    conn: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore(), repo=repo)
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    with _env("C5T_DB", str(conn.execute("PRAGMA database_list").fetchone()[2])):
        with pytest.raises(SystemExit):
            cli.main(["intent", "reopen", "--id", created.intent_id])
        assert (
            cli.main(
                [
                    "intent",
                    "reopen",
                    "--id",
                    created.intent_id,
                    "--reason",
                    "cli",
                    "--repo",
                    str(repo),
                    "--json",
                ]
            )
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["status"] == "open"
