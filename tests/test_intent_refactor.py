"""Test intent refactor, including test paths are case insensitive."""

from __future__ import annotations

import subprocess
from pathlib import Path

from _cached import copy_cached

from c5t.core.process import run_tool
from c5t.verification.loop import db, intent


def _git(repo: Path, *args: str) -> None:
    run_tool(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@copy_cached
def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo


def test_test_paths_are_case_insensitive() -> None:
    assert intent._is_test_path("Conftest.py")
    assert intent._is_conftest_path("Conftest.py")
    assert intent._is_test_path("TESTS/foo.py")


def test_changed_paths_include_untracked(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tests").mkdir()
    (repo / "tests" / "new_test.py").write_text("def test_x(): pass\n", encoding="utf-8")
    assert "tests/new_test.py" in intent._changed_paths(repo, "HEAD")


def test_refactor_rejects_root_conftest(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "conftest.py").write_text("", encoding="utf-8")
    connection = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(connection)
        created = intent.new_intent(
            connection,
            intent.IntentSpec(
                kind="refactor",
                title="refactor",
                scope=("README.md",),
                tests=("true",),
            ),
        )
        result = intent._verify_refactor(
            connection,
            created,
            repo,
            "HEAD",
            lambda *_: subprocess.CompletedProcess([], 0, "", ""),
        )
        assert result.status == "failed"
        assert "conftest" in result.detail
    finally:
        connection.close()


def test_refactor_verify_records_proof(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    connection = db.connect(tmp_path / "c5t.db")
    try:
        db.migrate(connection)
        created = intent.new_intent(
            connection,
            intent.IntentSpec(
                kind="refactor",
                title="refactor",
                scope=("README.md",),
                tests=("true",),
            ),
        )
        result = intent._verify_refactor(
            connection,
            created,
            repo,
            "HEAD",
            lambda *_: subprocess.CompletedProcess([], 0, "", ""),
        )
        assert result.status == "verified"
        assert result.base_sha == intent._rev_parse(repo, "HEAD")
        assert result.scope_sha
    finally:
        connection.close()
