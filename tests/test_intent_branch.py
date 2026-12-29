"""Test intent branch, including new intent records branch and filters queries."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


@pytest.fixture
def conn(migrated_db: Path) -> Generator[object, None, None]:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _chore() -> intent.IntentSpec:
    return intent.IntentSpec("chore", "Chore", ("calc.py",))


def test_new_intent_records_branch_and_filters_queries(conn: object, make_repo) -> None:
    assert isinstance(conn, sqlite3.Connection)
    repo = make_repo("feat/branch")
    created = intent.new_intent(conn, _chore(), repo=repo)
    assert created.branch == "feat/branch"
    assert intent.find_open_intent(conn, branch="feat/branch") is not None
    assert intent.find_open_intent(conn, branch="other") is None
    assert intent.find_open_intent(conn).intent_id == created.intent_id


def test_branch_less_legacy_is_never_active_for_named_branch(conn: object, tmp_path: Path) -> None:
    assert isinstance(conn, sqlite3.Connection)
    legacy = intent.new_intent(conn, _chore())
    assert legacy.branch == ""
    assert intent.find_open_intent(conn, branch="feat/branch") is None
    assert intent.find_active_intent(conn, branch="feat/branch") is None


def test_check_path_rejects_other_branch(conn: object, make_repo) -> None:
    assert isinstance(conn, sqlite3.Connection)
    repo = make_repo("feat/branch")
    intent.new_intent(conn, _chore(), repo=repo)
    allowed = intent.check_path(conn, "calc.py", repo=repo, branch="feat/branch")
    assert allowed.allowed is True
    with pytest.raises(intent.IntentNotFound):
        intent.check_path(conn, "calc.py", repo=repo, branch="other")
    with pytest.raises(intent.IntentNotFound):
        intent.check_path(conn, "calc.py", repo=repo, branch="")


def test_detached_head_rejects_new_intent(conn: object, make_repo) -> None:
    assert isinstance(conn, sqlite3.Connection)
    repo = make_repo("feat/branch")
    _git(repo, "checkout", "--detach", "HEAD")
    with pytest.raises(intent.GitError, match="detached"):
        intent.new_intent(conn, _chore(), repo=repo)


def test_cli_new_records_branch(
    conn: object, make_repo, capsys: pytest.CaptureFixture[str]
) -> None:
    import os

    assert isinstance(conn, sqlite3.Connection)
    repo = make_repo("feat/branch")
    old = os.environ.get("C5T_DB")
    os.environ["C5T_DB"] = str(conn.execute("PRAGMA database_list").fetchone()[2])
    try:
        from c5t.verification.loop import cli

        assert (
            cli.main(
                [
                    "intent",
                    "new",
                    "--kind",
                    "chore",
                    "--title",
                    "branch",
                    "--scope",
                    "calc.py",
                    "--repo",
                    str(repo),
                    "--json",
                ]
            )
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["branch"] == "feat/branch"
    finally:
        if old is None:
            os.environ.pop("C5T_DB", None)
        else:
            os.environ["C5T_DB"] = old
