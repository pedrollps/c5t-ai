"""Session-scoped fixtures shared by the C5T test suite.

The e2e tests only need a tiny git repository with one commit. Building it with
seven ``git`` subprocesses per test dominates their wall time on Windows, so the
repository is seeded once per xdist worker and copied per test instead. The same
idea applies to the migrated SQLite file and the real gate report.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from c5t.core.process import run_tool


def _git(repo: Path, *args: str) -> None:
    run_tool(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _seed_repo(root: Path) -> Path:
    empty_template = root / "empty-template"
    empty_template.mkdir()
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", f"--template={empty_template}")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "calc.py").write_text("VALUE = 0\n", encoding="utf-8")
    _git(repo, "add", "calc.py")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "branch", "-m", "main")
    return repo


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Base repository shared by every test in this xdist worker."""
    return _seed_repo(tmp_path_factory.mktemp("repo-seed"))


@pytest.fixture(scope="session")
def branched_repo_template(
    repo_template: Path, tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str], Path]:
    """Return a cached template already checked out on the requested branch."""
    cache: dict[str, Path] = {}

    def template(branch: str) -> Path:
        if branch not in cache:
            target = tmp_path_factory.mktemp("repo-branch") / "repo"
            shutil.copytree(repo_template, target)
            _git(target, "switch", "-c", branch)
            cache[branch] = target
        return cache[branch]

    return template


@pytest.fixture
def make_repo(
    tmp_path: Path, branched_repo_template: Callable[[str], Path]
) -> Callable[[str], Path]:
    """Copy a branch template into the test's tmp_path (isolated working tree)."""

    def build(branch: str) -> Path:
        repo = tmp_path / "repo"
        shutil.copytree(branched_repo_template(branch), repo)
        return repo

    return build


@pytest.fixture(scope="session")
def db_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Migrated SQLite file copied per test instead of re-running seven migrations."""
    from c5t.verification.loop import db

    path = tmp_path_factory.mktemp("db-seed") / "c5t.db"
    connection = db.connect(path)
    try:
        db.migrate(connection)
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        connection.execute("PRAGMA journal_mode=DELETE").fetchone()
    finally:
        connection.close()
    return path


@pytest.fixture
def migrated_db(tmp_path: Path, db_template: Path) -> Path:
    target = tmp_path / "c5t.db"
    shutil.copy2(db_template, target)
    return target


@pytest.fixture(scope="session")
def gate_report_no_tests() -> object:
    """The real gate report (run_tests=False) shared by both repo_root assertions."""
    from c5t.verification.loop import gate, paths

    return gate.run_gate("c5t-core", repo=paths.repo_root(), run_tests=False)
