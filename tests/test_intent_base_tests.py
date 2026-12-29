"""Test intent base tests, including fix verify accepts committed test change."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


def _git(repo: Path, *args: str) -> None:
    run_tool(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _head(repo: Path) -> str:
    result = run_tool(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@copy_cached
def _build_repo(root: Path) -> Path:
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / ".gitignore").write_text(
        "__pycache__/\n*.pyc\n.pytest_cache/\n",
        encoding="utf-8",
    )
    (root / "tests").mkdir()
    (root / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_base():\n    assert calc.VALUE >= 0\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        '[tool.c5t]\npackages = ["calc"]\n',
        encoding="utf-8",
    )
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def conn(migrated_db: Path) -> sqlite3.Connection:
    connection = db.connect(migrated_db)
    yield connection
    connection.close()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _build_repo(tmp_path / "repo")


def test_fix_verify_accepts_committed_test_change(conn: sqlite3.Connection, repo: Path) -> None:
    base_sha = _head(repo)
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="fix commitado com teste novo",
            scope=("calc.py", "tests/test_calc.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    (repo / "tests" / "test_calc.py").write_text(
        "import calc\n\n\ndef test_base():\n    assert calc.VALUE >= 0\n"
        "\n\ndef test_new_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "tests/test_calc.py")
    _git(repo, "commit", "-qm", "fix commitado")

    result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base_sha)

    assert result.status == "verified", result.detail
    assert result.base_returncode == 1
    assert result.current_returncode == 0


def test_fix_verify_accepts_committed_new_test_file(conn: sqlite3.Connection, repo: Path) -> None:
    base_sha = _head(repo)
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="fix commitado com arquivo de teste novo",
            scope=("calc.py", "tests/test_new.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_new.py -q',),
        ),
    )
    (repo / "tests" / "test_new.py").write_text(
        "import calc\n\n\ndef test_new_value():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "tests/test_new.py")
    _git(repo, "commit", "-qm", "fix commitado com teste novo")

    result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base_sha)

    assert result.status == "verified", result.detail
    assert result.base_returncode == 1
    assert result.current_returncode == 0


def test_fix_verify_accepts_mixed_committed_and_dirty_test(
    conn: sqlite3.Connection, repo: Path
) -> None:
    # Guard: git status antigo ja passava; cobre o M sujo.
    base_sha = _head(repo)
    created = intent.new_intent(
        conn,
        intent.IntentSpec(
            kind="fix",
            title="fix com teste commitado e sujo",
            scope=("calc.py", "tests/test_calc.py"),
            hypothesis="VALUE comeca em 0",
            evidence="calc.py:1",
            tests=(f'"{sys.executable}" -m pytest tests/test_calc.py -q',),
        ),
    )
    test_file = repo / "tests" / "test_calc.py"
    test_file.write_text(
        "import calc\n\n\ndef test_base():\n    assert calc.VALUE >= 0\n"
        "\n\ndef test_committed():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "calc.py", "tests/test_calc.py")
    _git(repo, "commit", "-qm", "fix commitado")
    test_file.write_text(
        test_file.read_text(encoding="utf-8")
        + "\n\ndef test_dirty():\n    assert calc.VALUE == 1\n",
        encoding="utf-8",
    )

    result = intent.verify_intent(conn, created.intent_id, repo=repo, base=base_sha)

    assert result.status == "verified", result.detail
    assert result.base_returncode == 1
    assert result.current_returncode == 0
