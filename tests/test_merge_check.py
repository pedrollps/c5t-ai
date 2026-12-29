"""Test merge check, including merge check accepts verified scope."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


@pytest.fixture
def conn(migrated_db: Path):
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run_tool(["git", *args], cwd=repo, check=check, capture_output=True, text=True)


def _chore(scope: str = "calc.py") -> intent.IntentSpec:
    return intent.IntentSpec("chore", "Chore", (scope,))


def _commit(repo: Path, path: str, text: str, message: str, *, intent_id: str | None = None) -> str:
    (repo / path).write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    body = message if intent_id is None else f"{message}\n\nIntent: {intent_id}"
    _git(repo, "commit", "-qm", body)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_merge_check_accepts_verified_scope(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is True


def test_merge_check_denies_missing_trailer(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "no trailer")
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "missing Intent trailer" in " ".join(result.violations)


def test_merge_check_denies_divergent_content(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 2\n", "diverged", intent_id=created.intent_id)
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "content differs" in " ".join(result.violations)


def test_merge_check_denies_uncovered_path(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "other.py", "OTHER = 1\n", "outside", intent_id=created.intent_id)
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "other.py" in " ".join(result.violations)


def test_merge_check_denies_open_intent(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    intent.new_intent(conn, _chore(), repo=repo)
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "open" in result.reason.lower()


def test_merge_check_denies_dirty_worktree(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "clean" in result.reason.lower()


def test_merge_check_denies_failed_latest(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    failed = intent.new_intent(
        conn,
        intent.IntentSpec(
            "feature", "bad", ("calc.py",), tests=('python -c "raise SystemExit(1)"',)
        ),
        repo=repo,
    )
    intent.verify_intent(conn, failed.intent_id, repo=repo, base="HEAD")
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False


def test_merge_check_denies_canceled_commit(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    intent.cancel_intent(conn, created.intent_id, reason="test")
    replacement = intent.new_intent(conn, _chore(), repo=repo)
    assert (
        intent.verify_intent(conn, replacement.intent_id, repo=repo, base="HEAD").status
        == "verified"
    )
    result = intent.merge_check(conn, repo=repo, base="main")
    assert result.allowed is False
    assert "not verified" in " ".join(result.violations)


def test_merge_check_skips_legacy_before_cutoff(conn: sqlite3.Connection, make_repo) -> None:
    repo = make_repo("feat/merge")
    legacy = _commit(repo, "legacy.py", "LEGACY = 1\n", "legacy")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "strict", intent_id=created.intent_id)
    assert intent.merge_check(conn, repo=repo, base="main").allowed is False
    result = intent.merge_check(conn, repo=repo, base="main", legacy_before=legacy)
    assert result.allowed is True


def test_merge_check_cli_json(conn: sqlite3.Connection, make_repo, capsys) -> None:
    repo = make_repo("feat/merge")
    created = intent.new_intent(conn, _chore(), repo=repo)
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _commit(repo, "calc.py", "VALUE = 1\n", "in scope", intent_id=created.intent_id)
    import os

    old = os.environ.get("C5T_DB")
    os.environ["C5T_DB"] = str(conn.execute("PRAGMA database_list").fetchone()[2])
    try:
        from c5t.verification.loop import cli

        assert cli.main(["merge-check", "--base", "main", "--repo", str(repo), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["allowed"] is True
    finally:
        if old is None:
            os.environ.pop("C5T_DB", None)
        else:
            os.environ["C5T_DB"] = old
