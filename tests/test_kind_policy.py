"""Test kind policy, including chore production is rejected."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


@pytest.fixture
def conn(migrated_db: Path):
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


def _pass_tests() -> tuple[str, ...]:
    return (f'"{sys.executable}" -c "import sys; sys.exit(0)"',)


def test_chore_production_is_rejected(conn: sqlite3.Connection) -> None:
    with pytest.raises(intent.IntentValidationError, match="chore cannot touch production"):
        intent.new_intent(
            conn, intent.IntentSpec("chore", "x", ("src/c5t/verification/loop/foo.py",))
        )


def test_chore_non_production_is_allowed(conn: sqlite3.Connection) -> None:
    created = intent.new_intent(conn, intent.IntentSpec("chore", "x", ("calc.py",)))
    assert created.kind == "chore"


def test_feature_production_without_test_fails(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "c5t").mkdir()
    (repo / "c5t" / "foo.py").write_text("VALUE = 1\n", encoding="utf-8")
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            "feature", "x", ("src/c5t/verification/loop/foo.py",), tests=_pass_tests()
        ),
        repo=repo,
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "failed"
    assert "requires a new or modified test" in result.detail


def test_feature_production_with_test_verifies(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "c5t").mkdir()
    (repo / "c5t" / "foo.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_foo.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            "feature",
            "x",
            ("src/c5t/verification/loop/foo.py", "tests/test_foo.py"),
            tests=_pass_tests(),
        ),
        repo=repo,
    )
    result = intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")
    assert result.status == "verified"
