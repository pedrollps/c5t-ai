"""Resolve Git outside the working tree and query repository status for receipts."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any


def run_git(args: list[str], **options: Any) -> subprocess.CompletedProcess[Any]:
    """Run Git by absolute path with the caller's capture, timeout and exit policy."""
    from c5t.core.process import run_tool

    return run_tool(["git.exe" if os.name == "nt" else "git", *args], **options)


def run(worktree: Path, *args: str) -> str | None:
    """git's output, or None when git is missing, slow, or the folder is not a repo."""
    try:
        done = run_git(
            ["-C", str(worktree), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def head(worktree: Path) -> str | None:
    """The full HEAD commit, or None."""
    sha = (run(worktree, "rev-parse", "HEAD") or "").strip()
    return sha if len(sha) >= 40 else None
