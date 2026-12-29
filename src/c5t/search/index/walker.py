"""Walk a root folder and yield the files the scope lets into an index, grouped by folder."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from c5t.search.index.scope import Scope


def files(root: Path, scope: Scope, skip: Path | None = None) -> Iterator[tuple[Path, str]]:
    """(path, relative path with '/') for every allowed file under root, in sorted order.

    skip is a folder never walked into: the index folder itself.
    """
    skip_real = skip.resolve() if skip else None
    for current, dirs, names in os.walk(root):
        base = Path(current)
        dirs[:] = sorted(
            d for d in dirs if not scope.skip_dir(d) and (base / d).resolve() != skip_real
        )
        for name in sorted(names):
            path = base / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or scope.denied(rel):
                continue
            yield path, rel


def folder_key(rel: str, depth: int) -> str:
    """The folder a file is indexed under: its first depth folders, '.' for loose files."""
    parts = rel.split("/")[:-1]
    return "/".join(parts[:depth]) if parts else "."
