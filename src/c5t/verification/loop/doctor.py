"""Environment and safety checks for `c5t doctor`."""

from __future__ import annotations

import os
import platform
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import paths

SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx"})
SECRET_NAMES = frozenset({".env", "id_rsa", "id_ed25519"})
SKIP_DIRS = frozenset(
    {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".ruff_cache"}
)


@dataclass(frozen=True)
class DoctorReport:
    repo: str
    python: str
    sqlite: str
    db: str
    db_dir: str
    db_dir_writable: bool
    db_outside_repo: bool
    git: bool
    secret_files: tuple[str, ...]
    ok: bool


def _iter_files(repo: Path):
    for path in repo.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file():
            yield path


def _secret_files(repo: Path) -> tuple[str, ...]:
    found: list[str] = []
    for path in _iter_files(repo):
        name = path.name
        is_env = name == ".env" or (name.startswith(".env.") and name != ".env.example")
        if is_env or name in SECRET_NAMES or path.suffix.lower() in SECRET_SUFFIXES:
            found.append(path.relative_to(repo).as_posix())
    return tuple(sorted(found))


def _dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK)


def run(repo: Path | None = None) -> DoctorReport:
    """Check paths, database location, git and obvious secret files."""
    root = (repo or paths.repo_root()).resolve()
    db = paths.db_path()
    db_dir = db.parent

    try:
        outside = not db.is_relative_to(root)
    except ValueError:
        outside = True

    secrets = _secret_files(root)
    writable = _dir_writable(db_dir)
    ok = writable and outside and not secrets

    return DoctorReport(
        repo=str(root),
        python=platform.python_version(),
        sqlite=sqlite3.sqlite_version,
        db=str(db),
        db_dir=str(db_dir),
        db_dir_writable=writable,
        db_outside_repo=outside,
        git=(root / ".git").exists(),
        secret_files=secrets,
        ok=ok,
    )
