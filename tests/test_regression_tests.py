"""A test a verified fix brought in stays: listed automatically, held if removed or edited.

The owner, 13/12 (all A): the list is .c5t/regression-tests.txt; a change that unlists, deletes
or edits a listed test is held for their signature (INDETERMINATE, intent open), never refused.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent

LIST = ".c5t/regression-tests.txt"
TEST = "import calc\n\n\ndef test_value():\n    assert calc.VALUE == 1\n"


def _git(repo: Path, *args: str) -> str:
    done = run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return done.stdout


def _write(repo: Path, name: str, text: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text, encoding="utf-8")


def _repo(tmp_path: Path, *, listed: bool) -> Path:
    """calc.py at 1 with its test; with ``listed``, the test is already a regression test."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _write(repo, ".gitignore", "__pycache__/\n*.pyc\n.pytest_cache/\n")
    _write(repo, "pyproject.toml", '[tool.c5t]\npackages = ["calc"]\n')
    _write(repo, "calc.py", "VALUE = 1\n" if listed else "VALUE = 0\n")
    if listed:
        _write(repo, "tests/test_calc.py", TEST)
        _write(repo, LIST, "# list\ntests/test_calc.py::test_value\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "c5t.db")
    db.migrate(connection)
    yield connection
    connection.close()


def _feature(conn: sqlite3.Connection, *scope: str) -> intent.Intent:
    spec = intent.IntentSpec(
        kind="feature",
        title="change",
        scope=scope,
        tests=(f'"{sys.executable}" -m pytest tests -q -p no:cacheprovider',),
    )
    return intent.new_intent(conn, spec)


def _verify(conn: sqlite3.Connection, repo: Path, created: intent.Intent) -> intent.VerifyResult:
    _git(repo, "add", "-A")
    return intent.verify_intent(conn, created.intent_id, repo=repo, base="HEAD")


def _held(conn: sqlite3.Connection, result: intent.VerifyResult, finding: str) -> None:
    assert result.status == "indeterminate", result
    assert result.detail.startswith(intent.ANTIGAMING_HELD)
    assert finding in result.detail
    assert intent.get_intent(conn, result.intent_id).status == "open"


def test_verified_fix_lists_its_new_tests(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=False)
    _write(repo, "tests/test_calc.py", TEST)
    _git(repo, "add", "tests/test_calc.py")
    _write(repo, "calc.py", "VALUE = 1\n")
    spec = intent.IntentSpec(
        kind="fix",
        title="value",
        scope=("calc.py", "tests/test_calc.py"),
        hypothesis="VALUE starts at 0",
        evidence="calc.py:1",
        tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q -p no:cacheprovider',),
    )
    created = intent.new_intent(conn, spec)
    result = _verify(conn, repo, created)
    assert (result.status, result.detail) == ("verified", "red->green proven")
    assert "tests/test_calc.py::test_value\n" in _git(repo, "show", f":{LIST}")
    assert intent.check_staged(conn, repo=repo).allowed


def test_feature_lists_nothing(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=False)
    _write(repo, "calc.py", "VALUE = 1\n")
    _write(repo, "tests/test_calc.py", TEST)
    result = _verify(conn, repo, _feature(conn, "calc.py", "tests/test_calc.py"))
    assert result.status == "verified"
    assert not (repo / LIST).exists()


def test_deleting_a_listed_test_is_held(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=True)
    _write(
        repo, "tests/test_calc.py", "import calc\n\n\ndef test_other():\n    assert calc.VALUE\n"
    )
    result = _verify(conn, repo, _feature(conn, "tests/test_calc.py"))
    _held(conn, result, "tests/test_calc.py::test_value RG-removed")
    assert not intent.check_staged(conn, repo=repo).allowed


def test_editing_a_listed_test_is_held(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=True)
    _write(repo, "tests/test_calc.py", TEST.replace("== 1", ">= 1"))
    result = _verify(conn, repo, _feature(conn, "tests/test_calc.py"))
    _held(conn, result, "tests/test_calc.py::test_value RG-changed")


def test_unlisting_a_test_is_held(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=True)
    _write(repo, LIST, "# list\n")
    result = _verify(conn, repo, _feature(conn, LIST))
    _held(conn, result, "tests/test_calc.py::test_value RG-unlisted")


def test_moving_or_adding_tests_is_fine(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=True)
    moved = (
        "import calc\n\n\ndef test_new():\n    assert calc.VALUE > 0\n\n\n"
        + TEST.split("\n\n\n", 1)[1]
    )
    _write(repo, "tests/test_calc.py", moved)
    result = _verify(conn, repo, _feature(conn, "tests/test_calc.py"))
    assert result.status == "verified", result


def test_the_list_may_only_grow_outside_scope(conn: sqlite3.Connection, tmp_path: Path) -> None:
    repo = _repo(tmp_path, listed=True)
    created = _feature(conn, "calc.py")
    _write(repo, LIST, "# list\ntests/test_calc.py::test_value\ntests/test_calc.py::test_more\n")
    _git(repo, "add", LIST)
    assert intent.check_path(conn, LIST, repo=repo, intent_id=created.intent_id).allowed
    _write(repo, LIST, "# list\n")
    _git(repo, "add", LIST)
    assert not intent.check_path(conn, LIST, repo=repo, intent_id=created.intent_id).allowed
