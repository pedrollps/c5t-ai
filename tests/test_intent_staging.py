"""Test intent staging, including staged paths detects deleted."""

from __future__ import annotations

import argparse
import sqlite3
from collections.abc import Generator
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent, intent_cli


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
    (repo / "other.py").write_text("OTHER = 0\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo


def _chore(scope: str = "calc.py") -> intent.IntentSpec:
    return intent.IntentSpec("chore", "Chore", (scope,))


def test_staged_paths_detects_deleted(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent.new_intent(conn, _chore())
    _git(repo, "rm", "calc.py")
    assert intent.staged_paths(repo) == ["calc.py"]


def test_staged_paths_includes_both_sides_of_rename(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    intent.new_intent(conn, _chore("calc.py"))
    _git(repo, "mv", "calc.py", "renamed.py")
    assert intent.staged_paths(repo) == ["calc.py", "renamed.py"]


def test_staged_paths_includes_typechange(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    intent.new_intent(conn, _chore("calc.py"))
    blob = run_tool(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=repo,
        input="calc.py\n",
        text=True,
        check=True,
        capture_output=True,
    ).stdout.strip()
    _git(repo, "update-index", "--cacheinfo", f"120000,{blob},calc.py")
    assert intent.staged_paths(repo) == ["calc.py"]


def test_staged_paths_rejects_unmerged(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-qb", "side")
    (repo / "calc.py").write_text("SIDE\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "side")
    _git(repo, "checkout", "-q", "-")
    (repo / "calc.py").write_text("MAIN\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "main")
    merge = run_tool(
        ["git", "merge", "side"], cwd=repo, check=False, capture_output=True, text=True
    )
    assert merge.returncode != 0
    with pytest.raises(intent.IntentScopeError, match="unmerged staged path"):
        intent.staged_paths(repo)


def test_check_all_rejects_staged_and_path(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    args = argparse.Namespace(staged=True, path=["calc.py"])
    branch = intent.current_branch(repo)
    with pytest.raises(intent.IntentValidationError, match="cannot be combined"):
        intent_cli._check_all(conn, args, repo, branch)  # pyright: ignore[reportPrivateUsage]


def test_staged_entry_keeps_only_copy_destination() -> None:
    assert intent._staged_entry(["C100", "old.py", "new.py", ""], 0) == (  # pyright: ignore[reportPrivateUsage]
        ["new.py"],
        3,
    )


def test_staged_entry_rejects_malformed_status() -> None:
    with pytest.raises(intent.IntentError):
        intent._staged_entry(["M"], 0)  # pyright: ignore[reportPrivateUsage]


def test_staged_entry_ignores_empty_status() -> None:
    assert intent._staged_entry(["", "M", "calc.py", ""], 0) == (  # pyright: ignore[reportPrivateUsage]
        [],
        1,
    )


def test_check_staged_allows_deleted_in_scope(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    (repo / "calc.py").unlink()
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _git(repo, "rm", "calc.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is True


def test_check_staged_rejects_deleted_outside_scope(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "rm", "other.py")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is False
    assert "outside scope" in result.reason


def test_check_staged_warns_but_allows_worktree_divergence(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    repo = _repo(tmp_path)
    created = intent.new_intent(conn, _chore())
    (repo / "calc.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert (
        intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD").status == "verified"
    )
    _git(repo, "add", "calc.py")
    (repo / "calc.py").write_text("VALUE = 3\n", encoding="utf-8")
    result = intent.check_staged(conn, repo=repo)
    assert result.allowed is True
    assert "warning" in result.reason
