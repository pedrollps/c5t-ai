"""Fingerprints the worktree before and after a run, so c5t sees what the agent changed.

This is the backstop under the tool's own sandbox and the scope hook: whatever the agent
claims, a file that changed shows up here. Each file gets (size, mtime) and, when small
enough or protected, its sha256. Only the run's own folder and caches are skipped.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .protected import is_protected

# Only caches and git internals. .venv and .c5t are watched on purpose: changing either is
# a known way to get around the hook or fake a receipt.
SKIP_DIRS = frozenset({".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"})
HASH_LIMIT = 2 * 1024 * 1024  # bigger files are compared by size and mtime only


@dataclass(frozen=True)
class Changes:
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    modified: tuple[str, ...] = ()

    @property
    def all(self) -> tuple[str, ...]:
        return tuple(sorted({*self.added, *self.removed, *self.modified}))

    def as_dict(self) -> dict[str, list[str]]:
        return {
            "added": list(self.added),
            "removed": list(self.removed),
            "modified": list(self.modified),
        }


Fingerprint = dict[str, tuple[int, int, str]]


def take(
    root: Path,
    protected: Iterable[str],
    skip: Iterable[str] = SKIP_DIRS,
    skip_paths: Iterable[Path] = (),
) -> Fingerprint:
    """skip: folder names skipped anywhere; skip_paths: exact folders (e.g. the run folder)."""
    skip_set, pats = frozenset(skip), tuple(protected)
    skip_full = {p.resolve() for p in skip_paths}
    out: Fingerprint = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in skip_set and Path(dirpath, d).resolve() not in skip_full
        )
        for name in filenames:
            full = Path(dirpath, name)
            rel = full.relative_to(root).as_posix()
            try:
                st = full.lstat()
            except OSError:
                continue
            digest = ""
            if st.st_size <= HASH_LIMIT or is_protected(rel, pats):
                digest = _sha256(full)
            out[rel] = (st.st_size, st.st_mtime_ns, digest)
    out.update(_git_watch(root))
    return out


def _git_watch(root: Path) -> Fingerprint:
    """The parts of .git that run code or redirect it: hooks/ and config."""
    git = root / ".git"
    if not git.is_dir():
        return {}
    files = [git / "config"] if (git / "config").is_file() else []
    if (git / "hooks").is_dir():
        files += sorted(p for p in (git / "hooks").rglob("*") if p.is_file())
    out: Fingerprint = {}
    for full in files:
        st = full.lstat()
        out[full.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns, _sha256(full))
    return out


def compare(before: Fingerprint, after: Fingerprint) -> Changes:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(p for p in set(before) & set(after) if _differs(before[p], after[p]))
    return Changes(tuple(added), tuple(removed), tuple(modified))


def _differs(a: tuple[int, int, str], b: tuple[int, int, str]) -> bool:
    if a[2] and b[2]:
        return a[2] != b[2]
    return a[0] != b[0] or a[1] != b[1]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return "unreadable"
    return digest.hexdigest()
