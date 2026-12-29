"""Marks items STALE when a file they cite changed in Git since the commit they were made at.

For each live item with `files` and a `commit`, asks git which of those files differ between
that commit and HEAD (plus uncommitted changes). Items git can't answer for (no commit, an
unknown commit, not a repo) are listed as unchecked, never guessed fresh or stale.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .store import MemoryStore


@dataclass(frozen=True)
class StaleReport:
    stale: list[str]
    unchecked: list[str]


def _changed(root: Path, commit: str, files: tuple[str, ...]) -> list[str] | None:
    argv = ["git", "-C", str(root), "diff", "--name-only", commit, "--", *files]
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]


def mark_from_git(store: MemoryStore, root: Path) -> StaleReport:
    hit: list[str] = []
    unchecked = []
    for item in store.items():
        if not item.live or not item.files:
            continue
        if not item.commit:
            unchecked.append(item.id)
            continue
        found = _changed(root, item.commit, item.files)
        if found is None:
            unchecked.append(item.id)
        elif found:
            hit.append(item.id)
    return StaleReport(store.mark_items_stale(hit), unchecked)
