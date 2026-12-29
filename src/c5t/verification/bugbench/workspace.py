"""Copies the bench project to a throwaway folder and applies a diff there with `git apply`.

The original project is never changed. `git apply --check` runs first, so a diff that does not
apply leaves nothing half done.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .result import InputError, ToolMissingError

GIT_TIMEOUT_S = 30


def _git() -> str:
    git = shutil.which("git")
    if git is None:
        raise ToolMissingError("git is not installed")
    return git


def copy(project: Path) -> Path:
    """A fresh copy of the project in a new temporary folder; the caller removes it."""
    target = Path(tempfile.mkdtemp(prefix="fxbug-")) / "project"
    shutil.copytree(project, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return target


def apply(folder: Path, diff: str) -> None:
    """Apply the diff inside `folder`; InputError when it is empty or does not apply."""
    if not diff.strip():
        raise InputError("the diff is empty")
    git = _git()
    for args in (["apply", "--check"], ["apply"]):
        done = subprocess.run(  # noqa: S603 (fixed argv; the diff comes on stdin)
            [git, *args, "-"],
            input=diff.encode("utf-8"),
            cwd=folder,
            capture_output=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
        if done.returncode != 0:
            lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
            tail = (lines or ["no message"])[-1]
            raise InputError(f"diff does not apply: {tail}")


def remove(folder: Path) -> None:
    shutil.rmtree(folder.parent, ignore_errors=True)
