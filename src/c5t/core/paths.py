"""Canonical paths for c5t-harness.

The repository lives on the Windows side; operational state (SQLite, logs,
artifacts) lives outside it, under %LOCALAPPDATA%\\c5t by default.
"""

from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    """Return the checkout root containing src, migrations and fixtures."""
    return Path(__file__).resolve().parents[3]


def data_dir() -> Path:
    """Return the operational data directory, never inside the repository."""
    override = os.environ.get("C5T_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return (Path(local) / "c5t").resolve()
    return (Path.home() / ".local" / "share" / "c5t").resolve()


def db_path() -> Path:
    """Return the SQLite database path (override with C5T_DB)."""
    override = os.environ.get("C5T_DB")
    if override:
        return Path(override).expanduser().resolve()
    return data_dir() / "c5t.db"
